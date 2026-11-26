"""Сноски ответа: какие ссылки подтверждены, какое место страницы выделить, как пронумеровать. PDF не нужен."""

from mechanic.agent.citations import cite
from mechanic.domain import ManualFragment
from mechanic.manuals.passages import find_passage

OPERATION = "ЯМЗ-236М2. Руководство по эксплуатации"
REPAIR = "ЯМЗ-236М2. Руководство по ремонту"
PAGE_23 = "\n".join([
    "23",
    "1. Осмотреть двигатель, очистить его от пыли и грязи.",
    "2. Проверить момент затяжки гаек шпилек крепления",
    "головок цилиндров и, при необходимости, подтянуть их",
    "тарированным ключом моментом 240-260 Н·м (24-26 кгс·м)",
    "в порядке, указанном на рисунках 6 и 7.",
    "3. Проверить тепловые зазоры в приводе клапанов.",
])
PAGE_31 = "\n".join([
    "31",
    "РЕГУЛИРОВКА КЛАПАННОГО МЕХАНИЗМА",
    "Величина теплового зазора у впускного и выпускного клапанов",
    "устанавливается одинаковой и регулируется в пределах 0,25-0,30 мм.",
])
PAGES = {(OPERATION, 23): PAGE_23, (OPERATION, 31): PAGE_31, (REPAIR, 5): "5\nОбщие сведения"}


def read_page(document: str, page: int) -> ManualFragment | None:
    text = PAGES.get((document, page))
    return ManualFragment(document=document, page=page, text=text) if text is not None else None


def test_passage_is_found_by_numbers_and_words() -> None:
    passage = find_passage("Гайки головки тянут моментом 240–260 Н·м", PAGE_23)
    highlighted = [passage.lines[index] for index in passage.highlight]
    assert any("240-260" in line for line in highlighted)
    # Вокруг места — строка контекста, а не вся страница.
    assert len(passage.lines) <= len(highlighted) + 2


def test_without_common_words_nothing_is_highlighted() -> None:
    passage = find_passage("Свист ремня генератора на морозе", PAGE_23)
    assert passage.highlight == [] and passage.first_line == 0


def test_citations_are_numbered_by_place_and_markers_keep_original_text() -> None:
    answer = (
        f"Гайки головки тянут моментом 240–260 Н·м [{OPERATION}, стр. 23].\n"
        f"Зазор клапанов 0,25–0,30 мм, одинаковый для впуска и выпуска [там же, стр. 31].\n"
        f"Ещё раз про момент 240–260 Н·м [{OPERATION}, стр. 23].\n"
        f"Чужая страница [{OPERATION}, стр. 99] и непрочитанная [{REPAIR}, стр. 7]."
    )
    seen = {(OPERATION, 23), (OPERATION, 31), (REPAIR, 5)}
    sources, citations, markers = cite(answer, seen, read_page)

    assert [(source.document, source.page) for source in sources] == [(OPERATION, 23), (OPERATION, 31)]
    # Одно и то же место дважды — одна сноска; «там же» — последний названный документ.
    assert [(citation.number, citation.page) for citation in citations] == [(1, 23), (2, 31)]
    assert [(marker.text, marker.numbers) for marker in markers] == [
        (f"[{OPERATION}, стр. 23]", [1]), ("[там же, стр. 31]", [2]), (f"[{OPERATION}, стр. 23]", [1]),
    ]
    zazor = citations[1]
    assert any("0,25-0,30" in zazor.lines[index] for index in zazor.highlight)
    # Номер строки на странице — чтобы выделить её на изображении.
    assert zazor.lines[0] == PAGE_31.split("\n")[zazor.first_line]


def test_numbers_from_document_title_are_not_pages() -> None:
    answer = f"Момент 240–260 Н·м [{OPERATION}, стр. 23, 31; ЯМЗ-236М2, ЯМЗ-238М2]."
    sources, _citations, markers = cite(answer, {(OPERATION, 23), (OPERATION, 31), (OPERATION, 2)}, read_page)
    assert [source.page for source in sources] == [23, 31]
    assert markers[0].numbers == [1, 2]
