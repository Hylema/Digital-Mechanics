"""Записи поискового индекса: фрагменты, строки нормативов, рисунки, подписи таблиц. PDF не нужен."""

import pytest

from mechanic.domain import FigureRef
from mechanic.manuals.headings import DocumentStyles, document_sections
from mechanic.manuals.parsing import PARSER_VERSION, ParsedDocument, ParsedPage
from mechanic.manuals.records import RecordKind, TableCaptions, document_records, has_norm_value


@pytest.mark.parametrize("line", [
    "- для впускных клапанов: 0,30-0,40 мм,",
    "Момент затяжки должен быть Мкр = 73,54 ± 4,9 Н•м.",
    "редукционный клапан 700-800 700-800 700-800",
    "(7,0-8,0) (7,0-8,0)",
    "25 +0,015",
    "Температура начала открытия термостата 80 °С",
    "Заправочная ёмкость системы смазки 28 л",
    "Порядок работы цилиндров 1-4-2-5-3-6",
])
def test_norm_values_are_found(line: str) -> None:
    assert has_norm_value(line)


@pytest.mark.parametrize("line", [
    "Штанга толкателя 236-1007176-А2",
    "Снять крышку головки цилиндров",
    "Таблица 3 – Размерные группы",
    "2013 год выпуска, в 2 местах",
])
def test_other_lines_are_not_norms(line: str) -> None:
    assert not has_norm_value(line)


def test_table_continuation_gets_caption_of_the_nearest_table_with_that_number() -> None:
    pages = [
        ParsedPage(page=1, text="Таблица 3\nМоменты затяжки резьбовых соединений\nБолты головки 235 Н·м"),
        ParsedPage(page=2, text="Продолжение таблицы 3\nГайки шатунов 98 Н·м"),
        ParsedPage(page=3, text="Таблица 3 Размеры и зазоры\nЗазор 0,25 мм"),
        ParsedPage(page=4, text="Окончание табл. 3\nЗазор 0,30 мм"),
    ]
    tables = TableCaptions(pages)
    # Название таблицы на следующей строке после номера.
    assert tables.at(1, 3) == "Таблица 3. Моменты затяжки резьбовых соединений"
    assert tables.at(2, 2) == "Таблица 3. Моменты затяжки резьбовых соединений"
    # Номера повторяются: продолжение берёт ближайшую предыдущую таблицу с этим номером.
    assert tables.at(4, 2) == "Таблица 3. Размеры и зазоры"
    # До подписи таблицы на странице таблицы нет.
    assert tables.at(1, 0) == ""


def test_norm_rows_lead_to_their_fragment_and_figures_get_their_own_records() -> None:
    figure = FigureRef(number="12", caption="Схема натяжения ремня: 1 — шкив; 2 — ремень.", page=2)
    pages = [
        ParsedPage(page=1, text="\n".join([
            "Таблица 1 Нормативы",
            "Натяжение ремня проверяют нажатием на ветвь (см. рис. 12).",
            "Прогиб ремня 10-15 мм",
            "(1,0-1,5)",
        ])),
        ParsedPage(page=2, text="Рис. 12. Схема натяжения ремня:\n1 — шкив; 2 — ремень.", figures=[figure]),
    ]
    parsed = ParsedDocument(source_sha256="x", parser_version=PARSER_VERSION, ocr_available=True, pages=pages)
    sections = document_sections(pages, DocumentStyles(pages=[{}, {}], body_size=10.0))
    records = document_records(parsed, sections, {(2, "12"): "натяжной ролик и стрелка прогиба ремня"})

    [chunk] = [record for record in records if record.kind == RecordKind.TEXT and record.page == 1]
    rows = [record for record in records if record.kind == RecordKind.ROW]
    assert [row.row for row in rows] == ["Прогиб ремня 10-15 мм", "Прогиб ремня 10-15 мм (1,0-1,5)"]
    # Строка норматива ищется сама по себе, а судье и агенту ведёт к своему фрагменту.
    assert all(row.parent("doc") == chunk.parent("doc") and row.text == chunk.text for row in rows)
    assert rows[0].indexed == "Таблица 1. Нормативы\nПрогиб ремня 10-15 мм"
    assert chunk.figures == [figure]

    [drawing] = [record for record in records if record.kind == RecordKind.FIGURE]
    assert drawing.page == 2 and drawing.figures == [figure]
    # Рисунок находится по подписи, по строкам со ссылкой на него и по описанию изображения.
    assert "Схема натяжения ремня" in drawing.text
    assert "Натяжение ремня проверяют нажатием на ветвь" in drawing.text
    assert "натяжной ролик" in drawing.text
    assert drawing.parent("doc") != chunk.parent("doc")
