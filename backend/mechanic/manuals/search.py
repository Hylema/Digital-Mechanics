"""Поиск по руководствам по ремонту: общий интерфейс и заглушка.

Настоящий поиск — `mechanic.manuals.index.ManualIndex` (встроенный Qdrant по PDF).
Заглушка нужна, пока индекс не собран: она отдаёт условные фрагменты без
содержания руководства, чтобы можно было пройти путь «поиск → ссылка → заявка».
"""

from typing import Protocol

from mechanic.domain import ManualContents, ManualFragment

_STUB_TEXT = "[ЗАГЛУШКА] Текст страницы появится после индексации руководств заказчика."


# Границы меток релевантности по оценке реранкера `BAAI/bge-reranker-v2-m3-int8` (сигмоида его
# оценки). Подобраны 22.11 на эталоне `evals/search/cases.json`: при «средней» от 0,15 у 9 из 15
# вопросов, ответа на которые в руководствах нет, вся выдача получает «низкую», а страница ответа
# получает «низкую» у 7 из 134 вопросов, где ответ есть (чаще всего таблица неисправностей на
# разговорный вопрос). Порог выше прячет настоящие ответы: при 0,35 «низкую» получают 20 из 134.
# У другой модели оценки другие: при смене реранкера пороги подбираются заново на эталоне.
# Эталон evals/search был составлен по старым руководствам и удалён 26.11; на руководствах
# заказчика пороги не перепроверены.
RELEVANCE_HIGH = 0.5
RELEVANCE_MEDIUM = 0.15
# Сколько фрагментов оставляем всегда, даже если у всех оценка низкая: пусть модель увидит лучшее из найденного.
KEEP_AT_LEAST = 3
# Константа слияния порядка реранкера и порядка отбора (RRF).
FUSION_K = 10
# Вес порядка отбора при слиянии. Вопрос механика: реранкер читает сам вопрос и решает почти всё.
QUESTION_RETRIEVAL_WEIGHT = 0.5
# Первое сообщение: кандидаты собраны тремя запросами (причины, проверка, признаки), а реранкер
# читает один общий запрос по названию неисправности. На эталоне он ставил нужные страницы не
# лучше порядка отбора, поэтому порядок решает отбор, а реранкер даёт метки.
FAULT_RETRIEVAL_WEIGHT = 4.0


def fused_order(scores: list[float], retrieval_weight: float) -> list[int]:
    """Порядок фрагментов по оценке реранкера с поправкой на порядок отбора.

    scores — оценки реранкера в порядке отбора. Место в каждом из двух порядков даёт
    1 / (FUSION_K + место); место при отборе входит с весом retrieval_weight. Реранкер
    плохо читает таблицы неисправностей («Причина — Способ устранения») и уводит их вниз,
    даже когда отбор поставил их наверх; слияние не даёт потерять такие страницы.
    """
    by_score = sorted(range(len(scores)), key=lambda index: -scores[index])
    rerank_place = {index: place for place, index in enumerate(by_score, start=1)}
    return sorted(
        range(len(scores)),
        key=lambda index: -(1 / (FUSION_K + rerank_place[index]) + retrieval_weight / (FUSION_K + index + 1)),
    )


def relevance_label(relevance: float | None) -> str | None:
    """Метка для модели: высокая, средняя или низкая. None — пересортировки не было."""
    if relevance is None:
        return None
    if relevance >= RELEVANCE_HIGH:
        return "высокая"
    return "средняя" if relevance >= RELEVANCE_MEDIUM else "низкая"


def keep_relevant(ranked: list[ManualFragment], limit: int) -> list[ManualFragment]:
    """Из упорядоченных фрагментов оставить не больше limit, отбросив слабые.

    Фрагменты с низкой оценкой отбрасываются, но первые KEEP_AT_LEAST остаются всегда.
    """
    kept = [
        fragment for position, fragment in enumerate(ranked)
        if position < KEEP_AT_LEAST or fragment.relevance is None or fragment.relevance >= RELEVANCE_MEDIUM
    ]
    return kept[:limit]


class ManualSearch(Protocol):
    """Поиск по руководствам на конкретный двигатель: быстрый отбор кандидатов и их оценка."""

    def candidates(self, engine: str, queries: list[str], limit: int) -> list[list[ManualFragment]]:
        """Кандидаты по каждому запросу, не больше limit на запрос. Все запросы идут в базу одним пакетом."""
        ...

    def rank(
        self, query: str, fragments: list[ManualFragment], limit: int, retrieval_weight: float, drop_weak: bool,
    ) -> list[ManualFragment]:
        """Оценить, насколько фрагменты отвечают на запрос, и вернуть лучшие с оценкой `relevance`.

        fragments — в порядке отбора. Итоговый порядок — оценка реранкера с поправкой на
        порядок отбора с весом retrieval_weight (см. `fused_order`). drop_weak — отбросить
        фрагменты с низкой оценкой (см. `keep_relevant`). Один вызов реранкера на весь
        список. Вызов долгий (секунды) и не трогает базу: его можно выполнять в отдельном потоке.
        """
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

    def candidates(self, engine: str, queries: list[str], limit: int) -> list[list[ManualFragment]]:
        document = self._document(engine)
        return [
            [ManualFragment(document=document, page=page, text=_STUB_TEXT) for page in self._PAGES[:limit]]
            for _query in queries
        ]

    def rank(
        self, query: str, fragments: list[ManualFragment], limit: int, retrieval_weight: float, drop_weak: bool,
    ) -> list[ManualFragment]:
        return fragments[:limit]

    def read_page(self, engine: str, document: str, page: int) -> ManualFragment | None:
        if document != self._document(engine):
            return None
        return ManualFragment(document=document, page=page, text=_STUB_TEXT)

    def page_image(self, engine: str, document: str, page: int) -> bytes | None:
        return None

    def contents(self, engine: str) -> list[ManualContents]:
        return []
