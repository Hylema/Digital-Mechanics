"""Замер поиска по руководствам на эталоне `search_cases.json`. Без --judge модель не вызывается.

Эталон — вопросы механика к руководствам заказчика со всеми страницами ответа, проверенными
чтением. Составлен агентами по тексту руководств без доступа к поиску, чтобы выдача не
подсказывала ответы. Формулировки поиска к каждому вопросу (`queries`) написал отдельный агент
по вопросу и оглавлению руководств, не видя их текста: так их пишет агент механика.

Поиск идёт в этом процессе по копии индекса: бэкенд может работать (встроенный Qdrant держит
один процесс). Этапы мерятся отдельно, числа кандидатов берутся из рабочего кода:

- отбор (`pool`) — есть ли страница ответа среди кандидатов вообще: иначе судья её не увидит;
  место первой страницы ответа; доля страниц ответа, попавших в кандидаты;
- судье (`shortlist`) — после сортировки реранкером, если кандидатов больше JUDGE_CAPACITY;
- судья (`--judge`, платно: вызов DeepSeek на вопрос) — признал ли он страницу ответа
  («отвечает» или «частично»), и для вопросов без ответа — сказал ли он «нет».

Для сравнения вариантов отбора: --without row figure — без строк нормативов или рисунков;
--single — одна формулировка, сам вопрос механика.

Запуск: .venv/bin/python evals/search_run.py [--stage pool|shortlist] [--judge] [--only <начало id> ...]
        [--qdrant <папка индекса>] [--misses]
"""

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mechanic.manuals.finder import PER_QUERY, ManualFinder  # noqa: E402
from mechanic.manuals.index import ManualIndex  # noqa: E402
from mechanic.manuals.judge import DeepSeekJudge, JudgeInput  # noqa: E402
from mechanic.manuals.records import RecordKind  # noqa: E402
from mechanic.manuals.search import JUDGE_CAPACITY, Answer, Candidate, SearchResult, Verdict  # noqa: E402
from mechanic.settings import Settings  # noqa: E402

CASES_FILE = Path(__file__).resolve().parent / "search_cases.json"
RUNS_DIR = Path(__file__).resolve().parent / "runs"
NO_ANSWER_KINDS = {"нет_ответа", "чужой_двигатель"}
# Сколько вызовов судьи идёт одновременно.
JUDGE_PARALLEL = 8


def pages_of(candidates: list[Candidate]) -> list[tuple[str, int]]:
    return [(candidate.fragment.document, candidate.fragment.page) for candidate in candidates]


def first_place(found: list[tuple[str, int]], relevant: set[tuple[str, int]]) -> int | None:
    return next((place for place, key in enumerate(found, start=1) if key in relevant), None)


class Totals:
    """Счёт по группе вопросов: сколько страниц ответа найдено на каждом этапе и сколько отказов судьи."""

    def __init__(self) -> None:
        self.cases = 0
        self.pool = 0
        self.shortlist = 0
        self.judged = 0
        self.answers = 0
        self.reciprocal = 0.0
        self.recall = 0.0
        self.no_answer = 0
        self.refused = 0

    def line(self, judged: bool) -> str:
        parts: list[str] = []
        if self.cases:
            parts += [
                f"{self.cases} с ответом",
                f"отбор {self.pool} ({self.pool / self.cases:.0%})",
                f"MRR {self.reciprocal / self.cases:.2f}",
                f"доля страниц {self.recall / self.cases:.2f}",
                f"до судьи {self.shortlist}",
            ]
            if judged:
                parts += [f"судья признал {self.judged}", f"«отвечает» {self.answers}"]
        if self.no_answer:
            parts.append(f"{self.no_answer} без ответа" + (f", судья сказал «нет» {self.refused}" if judged else ""))
        return ", ".join(parts)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage", choices=["pool", "shortlist"], default="shortlist")
    parser.add_argument(
        "--cut", choices=["reranker", "order"], default="reranker",
        help="как отсекать кандидатов сверх JUDGE_CAPACITY: реранкером (как в сервисе) или по порядку отбора",
    )
    parser.add_argument("--judge", action="store_true", help="оценить судьёй (платно: вызов DeepSeek на вопрос)")
    parser.add_argument("--only", nargs="*", default=[], help="вопросы с такими началами id")
    parser.add_argument("--qdrant", type=Path, help="папка индекса; без неё — рабочая data/qdrant")
    parser.add_argument("--without", nargs="*", default=[], choices=[kind.value for kind in RecordKind])
    parser.add_argument("--single", action="store_true", help="одна формулировка: вопрос механика")
    parser.add_argument("--misses", action="store_true", help="печатать вопросы, где страница ответа не найдена")
    args = parser.parse_args()
    if args.judge and args.stage == "pool":
        sys.exit("Судья читает кандидатов после отсечки: --judge только со --stage shortlist")

    cases = [
        case for case in json.loads(CASES_FILE.read_text(encoding="utf-8"))
        if not args.only or any(str(case["id"]).startswith(prefix) for prefix in args.only)
    ]
    settings = Settings()
    kinds = frozenset(RecordKind) - {RecordKind(kind) for kind in args.without}
    with tempfile.TemporaryDirectory() as temp:
        qdrant = Path(temp) / "qdrant"
        shutil.copytree(args.qdrant or settings.qdrant_path, qdrant, ignore=shutil.ignore_patterns(".lock"))
        index = ManualIndex(
            settings.manuals_dir, qdrant, settings.models_dir, settings.embedding_model,
            settings.reranker_model if args.stage == "shortlist" and args.cut == "reranker" else "",
        )
        index.check_model()
        judge = DeepSeekJudge(
            settings.deepseek_api_url, settings.deepseek_api_key, settings.judge_model,
            settings.judge_reasoning_effort, settings.judge_timeout_seconds,
        )
        finder = ManualFinder(index, judge)
        started = time.monotonic()
        # Кандидаты считаются по очереди (встроенный Qdrant и модели поиска — в этом потоке), а судья
        # по всем вопросам вызывается параллельно: это ожидание сети, а не работа процессора.
        prepared: list[tuple[dict[str, object], list[str], list[Candidate], list[Candidate], list[JudgeInput]]] = []
        for case in cases:
            engine = str(case["engine"])
            question = str(case["question"])
            queries = [question] if args.single else [str(query) for query in case["queries"]]
            pool = index.pool(engine, queries, PER_QUERY, kinds)
            shortlist = pool if args.stage == "pool" else index.rerank(question, engine, pool, JUDGE_CAPACITY)
            inputs = finder.judge_inputs(shortlist) if args.judge else []
            prepared.append((case, queries, pool, shortlist, inputs))
        slots = asyncio.Semaphore(JUDGE_PARALLEL)

        async def judged(case: dict[str, object], queries: list[str], inputs: list[JudgeInput]) -> SearchResult | str:
            """Итог судьи или текст ошибки: ошибка на одном вопросе не обрывает платный прогон по остальным."""
            async with slots:
                try:
                    return await judge.judge(str(case["engine"]), str(case["question"]), queries, inputs)
                except (httpx.HTTPError, ValueError) as error:
                    return f"{type(error).__name__}: {error}"

        outcomes: list[SearchResult | str | None] = [None] * len(prepared)
        if args.judge:
            outcomes = list(await asyncio.gather(*(judged(case, queries, inputs) for case, queries, _p, _s, inputs in prepared)))
        failures = {str(case["id"]): outcome for (case, *_rest), outcome in zip(prepared, outcomes) if isinstance(outcome, str)}
        results = [outcome if isinstance(outcome, SearchResult) else None for outcome in outcomes]
        by_kind: dict[str, Totals] = defaultdict(Totals)
        by_engine: dict[str, Totals] = defaultdict(Totals)
        overall = Totals()
        records: list[dict[str, object]] = []
        for (case, queries, pool, shortlist, _inputs), result in zip(prepared, results):
            if str(case["id"]) in failures:
                continue
            engine = str(case["engine"])
            question = str(case["question"])
            relevant = {(str(item["document"]), int(item["page"])) for item in case["relevant"]}  # type: ignore[union-attr]
            groups = [overall, by_kind[str(case["kind"])], by_engine[engine]]
            answerable = bool(relevant)
            record: dict[str, object] = {
                "id": case["id"], "kind": case["kind"], "engine": engine, "pool": len(pool),
                "pool_place": first_place(pages_of(pool), relevant),
                "shortlist_place": first_place(pages_of(shortlist), relevant),
                "shortlist": [f"{document[:14]} {page}" for document, page in pages_of(shortlist)],
            }
            if result is not None:
                judged_pages = [(item.candidate.fragment.document, item.candidate.fragment.page) for item in result.fragments]
                answers = [
                    (item.candidate.fragment.document, item.candidate.fragment.page)
                    for item in result.fragments if item.verdict == Verdict.ANSWERS
                ]
                record |= {
                    "answer": result.answer.value, "missing": result.missing,
                    "judged_place": first_place(judged_pages, relevant), "answers_place": first_place(answers, relevant),
                    "judged": [
                        f"{item.candidate.fragment.document[:14]} {item.candidate.fragment.page} {item.verdict.value}"
                        f"{'' if item.quote else ' (без выписки)'}"
                        for item in result.fragments
                    ],
                }
            records.append(record)
            for group in groups:
                if not answerable:
                    group.no_answer += 1
                    group.refused += result is not None and result.answer == Answer.NONE
                    continue
                group.cases += 1
                if record["pool_place"] is not None:
                    group.pool += 1
                    group.reciprocal += 1 / int(str(record["pool_place"]))
                group.recall += len(relevant & set(pages_of(pool))) / len(relevant)
                group.shortlist += record["shortlist_place"] is not None
                if result is not None:
                    group.judged += record["judged_place"] is not None
                    group.answers += record["answers_place"] is not None
            missed = answerable and (
                record["shortlist_place"] is None or (result is not None and record["judged_place"] is None)
            )
            wrong_refusal = not answerable and result is not None and result.answer != Answer.NONE
            if args.misses and (missed or wrong_refusal):
                found = ", ".join(f"{document[:12]} {page}" for document, page in pages_of(shortlist[:8]))
                want = ", ".join(f"{document[:12]} {page}" for document, page in sorted(relevant))
                print(f"✗ {case['id']} [{case['kind']}] {question}\n    ответ: {want or 'нет'}\n    найдено: {found}")
                if result is not None:
                    print(f"    судья: {result.answer.value}; {result.missing}; признал: {', '.join(record['judged'])}")  # type: ignore[arg-type]
        await judge.close()
        index.close()

    judged = args.judge
    print(f"\nВопросов: {len(cases)}, время {time.monotonic() - started:.0f} с, стадия {args.stage}, отсечка {args.cut}"
          f"{', судья' if judged else ''}{', без ' + ', '.join(args.without) if args.without else ''}"
          f"{', одна формулировка' if args.single else ''}")
    print(f"\nИтог: {overall_line(records, judged)}")
    print(f"  {overall.line(judged)}")
    print("\nПо видам:")
    for kind in sorted(by_kind):
        print(f"  {kind}: {by_kind[kind].line(judged)}")
    print("\nПо двигателям:")
    for engine in sorted(by_engine):
        print(f"  {engine}: {by_engine[engine].line(judged)}")
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"search-{datetime.now():%Y-%m-%d_%H-%M-%S}.json"
    out.write_text(json.dumps({"args": vars(args) | {"qdrant": str(args.qdrant)}, "cases": records, "failures": failures},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    if failures:
        print(f"\nСудья не ответил на {len(failures)} вопр. (в счёт не вошли):")
        for case_id, failure in failures.items():
            print(f"  {case_id}: {failure[:200]}")
    print(f"\nПо вопросам: {out}")


def overall_line(records: list[dict[str, object]], judged: bool) -> str:
    """Итог по всем вопросам с ответом."""
    answerable = [record for record in records if record["kind"] not in NO_ANSWER_KINDS]
    if not answerable:
        return "—"
    pool = sum(record["pool_place"] is not None for record in answerable)
    shortlist = sum(record["shortlist_place"] is not None for record in answerable)
    places = [int(str(record["pool_place"])) for record in answerable if record["pool_place"] is not None]
    line = (
        f"{len(answerable)} вопр.: страница ответа среди кандидатов {pool} ({pool / len(answerable):.0%}), "
        f"первой {sum(place == 1 for place in places)}, в первых 5 {sum(place <= 5 for place in places)}, "
        f"доходит до судьи {shortlist} ({shortlist / len(answerable):.0%})"
    )
    if judged:
        accepted = sum(record["judged_place"] is not None for record in answerable)
        answers = sum(record["answers_place"] is not None for record in answerable)
        line += f", судья признал {accepted} ({accepted / len(answerable):.0%}), из них «отвечает» {answers}"
    return line


if __name__ == "__main__":
    asyncio.run(main())
