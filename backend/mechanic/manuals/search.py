"""Поиск по руководствам: общий интерфейс, результат поиска и заглушка.

Настоящий поиск — `mechanic.manuals.finder.ManualFinder` (встроенный Qdrant по PDF и судья).
Устроен в три шага:

1. **Отбор** (`ManualIndex.pool`): агент присылает от трёх до пяти формулировок того, что ищет.
   По каждой — гибридный поиск (смысл и слова), выдачи сливаются: фрагмент, найденный
   несколькими формулировками, поднимается выше. Найденная строка норматива ведёт к своему
   фрагменту, рисунок — к своей записи.
2. **Сортировка реранкером** (`ManualIndex.rerank`) — только если отобранного больше, чем судья
   читает за раз (JUDGE_CAPACITY): реранкер bge оценивает каждого кандидата, лишние отсекаются.
3. **Судья** (`mechanic.manuals.judge`): модель читает вопрос и всех кандидатов сразу, с соседними
   строками и шапкой таблицы, и решает, какие из них отвечают. Судья ничего не выбрасывает по
   порогу: неподходящее он просто не называет. Если не отвечает ничего, поиск так и говорит:
   в руководствах ответа нет.

Заглушка нужна, пока индекс не собран: она отдаёт условные фрагменты без содержания
руководства, чтобы можно было пройти путь «поиск → ссылка → заявка».
"""

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel

from mechanic.domain import ManualContents, ManualFragment

_STUB_TEXT = "[ЗАГЛУШКА] Текст страницы появится после индексации руководств заказчика."

# Сколько кандидатов судья читает за раз: больше — сначала сортирует реранкер.
JUDGE_CAPACITY = 25
# Сколько фрагментов, признанных судьёй, получает агент.
RESULT_LIMIT = 8
# Константа слияния порядка реранкера и порядка отбора (RRF).
FUSION_K = 10
# Вес порядка отбора при слиянии с порядком реранкера: реранкер читает сам вопрос и решает больше.
RETRIEVAL_WEIGHT = 0.5


class CandidateKind(StrEnum):
    """Что найдено: фрагмент текста страницы или рисунок."""

    TEXT = "текст"
    FIGURE = "рисунок"


class Candidate(BaseModel):
    """Кандидат в ответ: фрагмент страницы или рисунок и то, как он нашёлся.

    start, end — строки фрагмента на странице [start, end); у рисунка — строка подписи.
    rows — строки нормативов этого фрагмента, совпавшие с формулировками поиска.
    score — слияние мест по формулировкам: чем больше формулировок нашли кандидата и чем
    выше, тем больше.
    """

    document_id: str
    kind: CandidateKind
    fragment: ManualFragment
    table: str
    start: int
    end: int
    rows: list[str]
    score: float


class Verdict(StrEnum):
    """Решение судьи о кандидате."""

    ANSWERS = "отвечает"
    PARTIAL = "частично"


class Answer(StrEnum):
    """Есть ли в найденном ответ на вопрос целиком."""

    FOUND = "есть"
    PARTIAL = "частично"
    NONE = "нет"


class JudgedFragment(BaseModel):
    """Фрагмент, который судья признал полезным для ответа.

    covers — какую часть вопроса он закрывает; quote — дословная выписка с ответом, проверенная
    по тексту фрагмента; пусто, если выписка в тексте не нашлась (тогда и вердикт не выше «частично»).
    """

    candidate: Candidate
    verdict: Verdict
    covers: str
    quote: str


class SearchResult(BaseModel):
    """Итог поиска: есть ли ответ, чего не хватает и фрагменты, лучшие первыми."""

    answer: Answer
    missing: str
    fragments: list[JudgedFragment]


def fused_order(scores: list[float], retrieval_weight: float) -> list[int]:
    """Порядок кандидатов по оценке реранкера с поправкой на порядок отбора.

    scores — оценки реранкера в порядке отбора. Место в каждом из двух порядков даёт
    1 / (FUSION_K + место); место при отборе входит с весом retrieval_weight. Реранкер
    плохо читает таблицы неисправностей («Причина — Способ устранения») и уводит их вниз,
    даже когда отбор поставил их наверх; слияние не даёт потерять такие страницы до судьи.
    """
    by_score = sorted(range(len(scores)), key=lambda index: -scores[index])
    rerank_place = {index: place for place, index in enumerate(by_score, start=1)}
    return sorted(
        range(len(scores)),
        key=lambda index: -(1 / (FUSION_K + rerank_place[index]) + retrieval_weight / (FUSION_K + index + 1)),
    )


class ManualSearch(Protocol):
    """Поиск по руководствам на конкретный двигатель."""

    async def find(self, engine: str, question: str, queries: list[str]) -> SearchResult:
        """Найти в руководствах на двигатель ответ на вопрос. question — что нужно найти, для судьи;
        queries — формулировки для поиска. Долго: секунды на отбор и оценку."""
        ...

    def read_page(self, engine: str, document: str, page: int) -> ManualFragment | None: ...

    def contents(self, engine: str) -> list[ManualContents]:
        """Оглавления руководств на двигатель: заголовки со страницами."""
        ...

    def page_image(self, engine: str, document: str, page: int) -> bytes | None:
        """Изображение страницы (JPEG) для показа модели. None — такой страницы или файла нет."""
        ...


class StubManualSearch:
    """Заглушка поиска: три условные страницы на каждый двигатель."""

    _PAGES: tuple[int, ...] = (142, 187, 201)

    def _document(self, engine: str) -> str:
        return f"{engine}. Руководство по ремонту"

    async def find(self, engine: str, question: str, queries: list[str]) -> SearchResult:
        document = self._document(engine)
        return SearchResult(answer=Answer.PARTIAL, missing="", fragments=[
            JudgedFragment(
                candidate=Candidate(
                    document_id="stub", kind=CandidateKind.TEXT, table="", start=0, end=1, rows=[], score=0.0,
                    fragment=ManualFragment(document=document, page=page, text=_STUB_TEXT),
                ),
                verdict=Verdict.PARTIAL, covers="", quote="",
            )
            for page in self._PAGES
        ])

    def read_page(self, engine: str, document: str, page: int) -> ManualFragment | None:
        if document != self._document(engine):
            return None
        return ManualFragment(document=document, page=page, text=_STUB_TEXT)

    def page_image(self, engine: str, document: str, page: int) -> bytes | None:
        return None

    def contents(self, engine: str) -> list[ManualContents]:
        return []
