"""Грубая проба качества поиска по руководствам. Модель (DeepSeek) не вызывается.

Набор пробных запросов: формулировки диагностики и вопросы механика. Страница
считается подходящей, если её текст совпал с регулярным выражением по теме
запроса. Это прикидка, а не точный замер: регулярки широкие и завышают оценку
для поиска по словам. Годится, чтобы сравнивать варианты поиска между собой.

Сравнивает варианты: модель эмбеддингов × пересортировка. Для каждой модели
эмбеддингов собирает свой индекс в отдельной папке рядом с рабочим.

Запуск (бэкенд остановить: моделям нужна память). Без аргументов — все варианты,
с аргументами — только названные:
    docker compose run --rm backend python dev/search_probe.py "e5-large" "MiniLM"

Индекс e5-large строится около получаса; пересортировка — 4–12 с на запрос.
"""

import json
import re
import sys
import time
from pathlib import Path

from mechanic.manuals.index import RESULT_LIMIT, ManualIndex, load_manifest
from mechanic.manuals.parsing import ManualParser
from mechanic.settings import Settings

MINILM = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
E5 = "intfloat/multilingual-e5-large"
BGE = "BAAI/bge-reranker-v2-m3-int8"
JINA = "jinaai/jina-reranker-v2-base-multilingual"
# (название, модель эмбеддингов, реранкер, папка индекса)
VARIANTS = [
    ("MiniLM", MINILM, "", "qdrant-probe-minilm"),
    ("MiniLM + bge", MINILM, BGE, "qdrant-probe-minilm"),
    ("MiniLM + jina", MINILM, JINA, "qdrant-probe-minilm"),
    ("e5-large", E5, "", "qdrant-probe-e5"),
    ("e5-large + bge", E5, BGE, "qdrant-probe-e5"),
    ("e5-large + jina", E5, JINA, "qdrant-probe-e5"),
]

# (двигатель, запрос, регулярка: страница подходит, если её текст совпал)
CASES = [
    # формулировки диагностики (как в ML-ответе)
    ("ЯМЗ-236М2", "Шум ремённого привода навесных агрегатов: проверка, регулировка, нормативы", r"натяжени\w+ (приводн\w+ )?ремн"),
    ("ЯМЗ-236М2", "Свист или писк при пуске и резком увеличении оборотов", r"натяжени\w+ (приводн\w+ )?ремн"),
    ("ЯМЗ-236М2", "Стук клапанов: проверка, регулировка, нормативы", r"(теплов\w+ )?зазор\w* (в )?клапанн\w+ механизм|регулировк\w+ (теплов\w+ )?зазор"),
    ("ЯМЗ-236М2", "Шум подшипника водяного насоса: причины", r"водян\w+ насос\w*"),
    ("ЯМЗ-236М2", "Жёсткая работа дизеля: причины", r"угол\w* опережения впрыск|[Сс]туки? в двигателе|двигатель стучит"),
    ("ЯМЗ-536", "Шум турбокомпрессора: причины", r"турбокомпрессор\w*.{0,200}(шум|свист|неисправн)|(шум|свист).{0,200}турбокомпрессор"),
    ("ЯМЗ-536", "Шум ремённого привода навесных агрегатов: проверка, регулировка, нормативы", r"(поликлинов\w+ ремн|натяжени\w+ ремн|натяжител\w+)"),
    ("ЯМЗ-536", "Стук клапанов: проверка, регулировка, нормативы", r"зазор\w* в клапанном механизме"),
    ("ЗМЗ-5234.10", "Детонационные стуки: причины", r"[Дд]етонаци"),
    ("ЗМЗ-5234.10", "Стук клапанов: проверка, регулировка, нормативы", r"зазор\w* между (клапан|коромысл)|регулировк\w+ зазор"),
    ("ЗМЗ-5234.10", "Прорыв газов через прокладку головки блока: причины", r"прокладк\w+ головк"),
    ("ЗМЗ-40905.10", "Шум привода газораспределительного механизма: причины", r"гидронатяжител|цеп\w+ привода"),
    ("ЗМЗ-40905.10", "Пропуски воспламенения в цилиндре: причины", r"пропуск\w+ (воспламенения|зажигания)|свеч\w+ зажигания"),
    ("ЗМЗ-40905.10", "Шум подшипника водяного насоса: причины", r"водян\w+ насос|насос\w* охлаждающ"),
    # вопросы механика с точным предметом
    ("ЯМЗ-236М2", "момент затяжки болтов крепления головки цилиндров", r"(болт|гайк)\w* (крепления )?головк\w+ цилиндр\w*.{0,300}Н[·\.]?м|момент\w* затяжки.{0,200}головк"),
    ("ЯМЗ-536", "какое давление масла в прогретом двигателе", r"давлени\w+ масла.{0,200}кПа|кПа.{0,200}давлени\w+ масла"),
    ("ЗМЗ-5234.10", "зазор между электродами свечи зажигания", r"зазор\w* между электродами"),
    ("ЗМЗ-40905.10", "порядок затяжки болтов головки цилиндров", r"болт\w+ (крепления )?головки (блока )?цилиндров|затяжк\w+ болтов головки"),
    ("ЗМЗ-40905.10", "какое масло заливать в двигатель и сколько", r"(заправочн\w+ (объ[её]м|[её]мкост)|объ[её]м масла|[её]мкость системы смазки)"),
    ("ЯМЗ-536", "как часто менять масляный фильтр", r"(замен\w+|смен\w+) (сменн\w+ )?(масл\w+ фильтр|фильтр\w* (для )?очистки масла)|периодичност"),
]


def relevant_pages(settings: Settings) -> list[set[tuple[str, int]]]:
    """Подходящие страницы каждого запроса: (название документа, страница)."""
    parser = ManualParser(settings.manuals_dir)
    documents = load_manifest(settings.manuals_dir)
    found: list[set[tuple[str, int]]] = []
    for engine, _query, pattern in CASES:
        expression = re.compile(pattern, re.DOTALL | re.IGNORECASE)
        pages: set[tuple[str, int]] = set()
        for document in documents:
            if engine in document.engines:
                parsed = parser.parse(document.id, document.file)
                pages.update((document.title, page.page) for page in parsed.pages if expression.search(page.text))
        found.append(pages)
    return found


def main() -> None:
    settings = Settings()
    only = sys.argv[1:]
    relevant = relevant_pages(settings)
    summary: list[dict[str, object]] = []
    for name, embedding_model, reranker, folder in VARIANTS:
        if only and name not in only:
            continue
        index = ManualIndex(
            settings.manuals_dir, settings.data_dir / folder, settings.models_dir, embedding_model, reranker,
        )
        if index.is_empty():
            started = time.monotonic()
            index.rebuild()
            print(f"[{name}] индекс собран за {time.monotonic() - started:.0f} с", flush=True)
        first = top3 = top6 = 0
        precision = 0.0
        seconds = 0.0
        misses: list[str] = []
        for (engine, query, _pattern), pages in zip(CASES, relevant):
            started = time.monotonic()
            results = index.search(engine, query)[:RESULT_LIMIT]
            seconds += time.monotonic() - started
            hits = [(fragment.document, fragment.page) in pages for fragment in results]
            first += bool(hits[:1] and hits[0])
            top3 += any(hits[:3])
            top6 += any(hits)
            precision += sum(hits) / RESULT_LIMIT
            if not any(hits[:3]):
                misses.append(f"{engine}: {query[:50]}")
        index.close()
        total = len(CASES)
        row = {
            "вариант": name, "первый подходит": f"{first}/{total}", "есть в первых 3": f"{top3}/{total}",
            "есть в первых 6": f"{top6}/{total}", "доля подходящих в выдаче": round(precision / total, 2),
            "секунд на запрос": round(seconds / total, 2),
        }
        summary.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        for miss in misses:
            print("    мимо в первых 3:", miss, flush=True)
    print("ИТОГ")
    for row in summary:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
