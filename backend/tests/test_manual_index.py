"""Настоящий индекс руководств: то, что должно держаться при любом устройстве поиска.

Изоляция по двигателю, устойчивость к любому запросу, совпадение фрагментов со
страницами PDF, полнота индекса. Качество выдачи на эталонных вопросах мерит
`evals/search_run.py`, здесь — только то, что проверяется однозначно. Модель DeepSeek
не вызывается.

Нужны собранный индекс (`data/qdrant`) и скачанные модели поиска; без индекса тесты
пропускаются. Индекс копируется во временную папку: встроенный Qdrant держит один
процесс, а бэкенд может быть запущен. Индекс, собранный в другой папке, проверяется
так: `TEST_QDRANT_PATH=<папка> python -m pytest tests/test_manual_index.py`.
"""

import json
import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from mechanic.manuals.index import ALL_KINDS, COLLECTION, ManualIndex
from mechanic.manuals.parsing import ManualParser, load_manifest
from mechanic.manuals.records import RecordKind
from mechanic.manuals.search import Candidate
from mechanic.settings import Settings

SETTINGS = Settings(deepseek_api_key="не нужен")
QDRANT_PATH = Path(os.environ.get("TEST_QDRANT_PATH") or SETTINGS.qdrant_path)
LIMIT = 20

pytestmark = pytest.mark.skipif(
    not (QDRANT_PATH / "collection" / COLLECTION).exists(),
    reason="индекс руководств не собран (python -m mechanic.cli.index)",
)

# Узлы, которых у двигателя нет: по ним легко притянуть чужое руководство.
FOREIGN_TOPICS = {
    "ЯМЗ-236М2": ["шум турбокомпрессора", "зазор между электродами свечи зажигания", "датчик детонации"],
    "ЯМЗ-536": ["регулировка карбюратора", "зазор между электродами свечи зажигания", "гидронатяжитель цепи"],
    "ЗМЗ-5234.10": ["угол опережения впрыскивания топлива ТНВД", "шум турбокомпрессора", "форсунки дизеля"],
    "ЗМЗ-40904.10": ["угол опережения впрыскивания топлива ТНВД", "шум турбокомпрессора", "карбюратор"],
    "ЗМЗ-40905.10": ["угол опережения впрыскивания топлива ТНВД", "шум турбокомпрессора", "карбюратор"],
}
COMMON_TOPICS = ["момент затяжки болтов крепления головки цилиндров", "давление масла", "натяжение ремня"]

# Запросы, на которых поиск не должен падать и не должен выходить за руководства двигателя.
ODD_QUERIES = [
    "и в на с по",
    "как",
    "F05",
    "0,25",
    "Н·м",
    "ЯМЗ-236М2",
    "КЛАПАН",
    "valve clearance",
    "🔧 стучит 🔧",
    "'; DROP TABLE manuals; --",
    "зазор\nклапанов\t\t",
    "момент затяжки " * 400,
]
# Запросы без единой буквы или цифры: искать нечего.
EMPTY_QUERIES = ["", "   ", "???", "—", "\n\t"]


@pytest.fixture(scope="module")
def index(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ManualIndex]:
    qdrant = tmp_path_factory.mktemp("index") / "qdrant"
    shutil.copytree(QDRANT_PATH, qdrant, ignore=shutil.ignore_patterns(".lock"))
    manual_index = ManualIndex(
        SETTINGS.manuals_dir, qdrant, SETTINGS.models_dir, SETTINGS.embedding_model, reranker_model="",
    )
    manual_index.check_model()
    yield manual_index
    manual_index.close()


@pytest.fixture(scope="module")
def engine_documents() -> dict[str, set[str]]:
    """Двигатель → названия руководств на него."""
    documents: dict[str, set[str]] = {}
    for document in load_manifest(SETTINGS.manuals_dir):
        for engine in document.engines:
            documents.setdefault(engine, set()).add(document.title)
    return documents


def pool(index: ManualIndex, engine: str, query: str, limit: int = LIMIT) -> list[Candidate]:
    return index.pool(engine, [query], limit, ALL_KINDS)


def fleet_engines() -> list[str]:
    fleet = json.loads(SETTINGS.vehicles_file.read_text(encoding="utf-8"))
    return sorted({vehicle["engine_model"] for vehicle in fleet["vehicles"]})


def test_every_fleet_engine_has_a_manual(engine_documents: dict[str, set[str]]) -> None:
    missing = [engine for engine in fleet_engines() if engine not in engine_documents]
    assert not missing, f"нет руководств на двигатели парка: {missing}"


@pytest.mark.parametrize("engine", fleet_engines())
def test_results_come_only_from_manuals_of_the_engine(
    index: ManualIndex, engine_documents: dict[str, set[str]], engine: str,
) -> None:
    for query in COMMON_TOPICS + FOREIGN_TOPICS.get(engine, []):
        found = pool(index, engine, query)
        assert found, f"{engine}: пусто по запросу «{query}»"
        foreign = {candidate.fragment.document for candidate in found} - engine_documents[engine]
        assert not foreign, f"{engine}: по запросу «{query}» пришли чужие руководства {foreign}"


def test_shared_manual_serves_both_engines(index: ManualIndex) -> None:
    query = "порядок затяжки болтов головки цилиндров"
    first = pool(index, "ЗМЗ-40904.10", query)
    second = pool(index, "ЗМЗ-40905.10", query)
    assert first and [item.fragment.source() for item in first] == [item.fragment.source() for item in second]


@pytest.mark.parametrize("engine", ["КамАЗ-740", "", "ямз-236м2", "ЯМЗ-236"])
def test_unknown_engine_finds_nothing(index: ManualIndex, engine: str) -> None:
    """Двигатель сравнивается дословно: похожее название не открывает чужое руководство."""
    assert pool(index, engine, "зазор клапанов") == []


@pytest.mark.parametrize("query", ODD_QUERIES)
def test_odd_queries_stay_within_engine(
    index: ManualIndex, engine_documents: dict[str, set[str]], query: str,
) -> None:
    found = pool(index, "ЯМЗ-536", query)
    assert len(found) <= LIMIT
    assert {candidate.fragment.document for candidate in found} <= engine_documents["ЯМЗ-536"]


@pytest.mark.parametrize("query", EMPTY_QUERIES)
def test_query_without_words_finds_nothing(index: ManualIndex, query: str) -> None:
    assert pool(index, "ЯМЗ-536", query) == []


def test_no_queries_no_results(index: ManualIndex) -> None:
    assert index.pool("ЯМЗ-536", [], LIMIT, ALL_KINDS) == []


@pytest.mark.parametrize("limit", [1, 5, 50])
def test_limit_is_respected(index: ManualIndex, limit: int) -> None:
    found = pool(index, "ЯМЗ-536", "давление масла", limit)
    assert 0 < len(found) <= limit


def test_repeating_a_query_does_not_change_the_order(index: ManualIndex) -> None:
    """Слияние формулировок: одна и та же формулировка дважды — тот же порядок, что и один раз."""
    once = index.pool("ЯМЗ-236М2", ["натяжение ремня генератора"], LIMIT, ALL_KINDS)
    twice = index.pool("ЯМЗ-236М2", ["натяжение ремня генератора"] * 2, LIMIT, ALL_KINDS)
    assert [item.fragment.source() for item in once] == [item.fragment.source() for item in twice]


def test_found_by_several_queries_goes_first(index: ManualIndex) -> None:
    """Кандидат, которого нашли несколько формулировок, выше найденного одной."""
    queries = ["тепловой зазор клапанов", "регулировка зазоров в клапанном механизме", "натяжение ремня генератора"]
    found = index.pool("ЯМЗ-236М2", queries, LIMIT, ALL_KINDS)
    assert found == sorted(found, key=lambda item: -item.score)
    assert "зазор" in found[0].fragment.text.lower()


def test_same_query_same_result(index: ManualIndex) -> None:
    first = pool(index, "ЗМЗ-5234.10", "детонация")
    assert first == pool(index, "ЗМЗ-5234.10", "детонация")


def test_norm_row_brings_its_fragment(index: ManualIndex) -> None:
    found = index.pool("ЯМЗ-536", ["тепловой зазор впускных клапанов 0,30-0,40 мм"], LIMIT, frozenset({RecordKind.ROW}))
    assert found and all(item.rows for item in found)
    # Строка норматива — строка своего фрагмента (у строки без букв впереди подпись из строк выше).
    for item in found:
        lines = item.fragment.text.split("\n")
        assert all(any(row.endswith(line) for line in lines) for row in item.rows), item.rows


def test_fragments_match_their_pdf_pages(tmp_path: Path) -> None:
    """Текст каждого фрагмента стоит на той странице PDF, на которую он ссылается, рисунок — на своей
    странице, и каждая страница с текстом целиком попала во фрагменты."""
    documents = {document.title: document for document in load_manifest(SETTINGS.manuals_dir)}
    parser = ManualParser(SETTINGS.manuals_dir)
    qdrant = tmp_path / "qdrant"
    shutil.copytree(QDRANT_PATH, qdrant, ignore=shutil.ignore_patterns(".lock"))
    client = QdrantClient(path=str(qdrant))
    try:
        points, offset = [], None
        while True:
            batch, offset = client.scroll(COLLECTION, limit=512, offset=offset, with_payload=True)
            points += batch
            if offset is None:
                break
    finally:
        client.close()
    covered: dict[tuple[str, int], list[str]] = {}
    for point in points:
        payload = point.payload or {}
        document = documents.get(str(payload["document"]))
        assert document is not None, f"запись из документа не по manifest.json: {payload['document']}"
        assert payload["engines"] == document.engines
        assert payload["document_id"] == document.id
        page = parser.parse(document).page(int(payload["page"]))
        assert page is not None, f"{document.title}: нет страницы {payload['page']}"
        if payload["kind"] == RecordKind.FIGURE:
            assert payload["figures"][0]["page"] == page.page
            continue
        assert str(payload["text"]) in page.text, f"{document.title}, стр. {page.page}: текст не с этой страницы"
        if payload["kind"] == RecordKind.TEXT:
            covered.setdefault((document.title, page.page), []).append(str(payload["text"]))
    for document in documents.values():
        for page in parser.parse(document).pages:
            if not page.searchable:
                continue
            chunks = covered.get((document.title, page.page))
            assert chunks, f"{document.title}: страница {page.page} с текстом не попала в индекс"
            lost = [line for line in page.text.split("\n") if not any(line in chunk for chunk in chunks)]
            assert not lost, f"{document.title}, стр. {page.page}: строки не попали во фрагменты: {lost[:3]}"
