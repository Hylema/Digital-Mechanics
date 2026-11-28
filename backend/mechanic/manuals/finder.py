"""Поиск по руководствам целиком: отбор по формулировкам, сортировка реранкером, судья.

Этим поиском пользуется инструмент агента `search_manual`, а замер поиска
(`evals/search_eval.py`) вызывает те же шаги по отдельности. Устройство шагов — в
`mechanic.manuals.search`.
"""

import asyncio

from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes

from mechanic.domain import ManualContents, ManualFragment
from mechanic.manuals.index import ALL_KINDS, ManualIndex
from mechanic.manuals.judge import NEIGHBOR_CHARS, JudgeInput, ManualJudge
from mechanic.manuals.search import JUDGE_CAPACITY, Candidate, SearchResult
from mechanic.observability import JSON_MIME, json_value, set_output, span_kind, tracer


def _pages(candidates: list[Candidate]) -> str:
    """Кандидаты в трейсе: документ, страница, вид и оценка отбора — без текста, он есть у судьи."""
    return json_value([
        {"document": item.fragment.document, "page": item.fragment.page, "kind": item.kind.value,
         "score": round(item.score, 4)}
        for item in candidates
    ])

# Сколько кандидатов даёт одна формулировка: при пяти формулировках судье в худшем случае
# достаётся около семидесяти кандидатов до сортировки реранкером.
PER_QUERY = 15


class ManualFinder:
    """Поиск по руководствам на индексе и судье."""

    def __init__(self, index: ManualIndex, judge: ManualJudge) -> None:
        self._index = index
        self._judge = judge

    async def shortlist(self, engine: str, question: str, queries: list[str]) -> list[Candidate]:
        """Кандидаты для судьи: отбор по всем формулировкам, а если их больше JUDGE_CAPACITY — лучшие по реранкеру.

        Отбор идёт в потоке сервиса (встроенный Qdrant держит один поток), оценка реранкером —
        в отдельном: это секунды, и сервис в это время отвечает на другие запросы.
        """
        with tracer.start_as_current_span("отбор", attributes=span_kind(OpenInferenceSpanKindValues.RETRIEVER) | {
            SpanAttributes.INPUT_VALUE: json_value({"engine": engine, "queries": queries}),
            SpanAttributes.INPUT_MIME_TYPE: JSON_MIME,
        }) as span:
            pool = self._index.pool(engine, queries, PER_QUERY, ALL_KINDS)
            span.set_attribute("mechanic.candidates", len(pool))
            set_output(span, _pages(pool), JSON_MIME)
        with tracer.start_as_current_span("реранкер", attributes=span_kind(OpenInferenceSpanKindValues.RERANKER) | {
            SpanAttributes.INPUT_VALUE: question,
            "mechanic.candidates": len(pool),
            "mechanic.capacity": JUDGE_CAPACITY,
        }) as span:
            shortlist = await asyncio.to_thread(self._index.rerank, question, engine, pool, JUDGE_CAPACITY)
            span.set_attribute("mechanic.shortlist", len(shortlist))
            set_output(span, _pages(shortlist), JSON_MIME)
        return shortlist

    def judge_inputs(self, candidates: list[Candidate]) -> list[JudgeInput]:
        """Кандидаты с соседними строками страницы: так их читает судья."""
        inputs: list[JudgeInput] = []
        for candidate in candidates:
            before, after = self._index.neighbors(candidate, NEIGHBOR_CHARS)
            inputs.append(JudgeInput(candidate=candidate, before=before, after=after))
        return inputs

    async def find(self, engine: str, question: str, queries: list[str]) -> SearchResult:
        shortlist = await self.shortlist(engine, question, queries)
        return await self._judge.judge(engine, question, queries, self.judge_inputs(shortlist))

    def read_page(self, engine: str, document: str, page: int) -> ManualFragment | None:
        return self._index.read_page(engine, document, page)

    def contents(self, engine: str) -> list[ManualContents]:
        return self._index.contents(engine)

    def page_image(self, engine: str, document: str, page: int) -> bytes | None:
        return self._index.page_image(engine, document, page)
