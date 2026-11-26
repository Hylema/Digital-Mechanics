"""Разбор руководств: подписи рисунков, ссылки на рисунки, распознавание страниц-картинок."""

import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from mechanic.domain import FigureRef, ManualFragment
from mechanic.manuals.index import fragment_figures
from mechanic.manuals.parsing import (
    PARSER_VERSION,
    ManualParser,
    ParsedDocument,
    ParsedPage,
    find_figures,
    ocr_available,
    referenced_figures,
)
from mechanic.storage.chats import ChatSession

needs_ocr = pytest.mark.skipif(not ocr_available(), reason="нет Tesseract с русским языком (есть в образе бэкенда)")


def test_caption_with_legend_on_next_lines() -> None:
    text = "\n".join([
        "Текст перед рисунком.",
        "Рис. 12. Схема натяжения ремня:",
        "1 — шкив; 2 — ремень;",
        "3 — натяжная планка.",
        "Следующий абзац про другое.",
    ])
    assert find_figures(text, page=48) == [
        FigureRef(number="12", caption="Схема натяжения ремня: 1 — шкив; 2 — ремень; 3 — натяжная планка.", page=48),
    ]


def test_caption_variants_and_mentions_are_not_captions() -> None:
    text = "\n".join([
        "Натяжение регулируют поворотом генератора (см. рис. 3).",
        "Рисунок 2.14 – Привод вентилятора.",
        "Обычный текст.",
        "Рис. 5",
        "Общий вид насоса.",
    ])
    figures = find_figures(text, page=7)
    assert [(figure.number, figure.caption) for figure in figures] == [
        ("2.14", "Привод вентилятора."),
        ("5", "Общий вид насоса."),
    ]


def test_referenced_figures() -> None:
    text = "Снять ремень (рис. 12), как показано на рисунке 2.14 и рис.3; повторно см. рис. 12. Рисковать не надо."
    assert referenced_figures(text) == ["12", "2.14", "3"]


def test_fragment_gets_figures_of_its_page_and_referenced_ones() -> None:
    own = FigureRef(number="1", caption="Общий вид.", page=2)
    other = FigureRef(number="7", caption="Схема затяжки.", page=9)
    page = ParsedPage(page=2, text="Затягивать в порядке, показанном на рис. 7 и рис. 99.", figures=[own])
    parsed = ParsedDocument(
        source_sha256="x", parser_version=PARSER_VERSION, ocr_available=True,
        pages=[ParsedPage(page=1, text=""), page, *[ParsedPage(page=n, text="") for n in range(3, 9)],
               ParsedPage(page=9, text="", figures=[other])],
    )
    # Рисунок 99 в документе не найден — к фрагменту не прикладывается.
    assert fragment_figures(parsed, page, page.text) == [own, other]


def test_figure_pages_can_be_cited() -> None:
    """Страницу рисунка агент называет механику, значит на неё можно сослаться."""
    chat = ChatSession(chat_id="c", vehicle=None, session_id="S-1", created_at=None, check=None, turns=0)  # type: ignore[arg-type]
    chat.remember([ManualFragment(
        document="Руководство", page=3, text="…", figures=[FigureRef(number="1", caption="Схема.", page=4)],
    )])
    assert chat.seen_sources == {("Руководство", 3), ("Руководство", 4)}


def _pdf_with_image_page(path: Path, lines: list[str]) -> None:
    """PDF из одной страницы-картинки с текстом: текстового слоя нет."""
    font = ImageFont.truetype("DejaVuSans.ttf", 44)
    image = Image.new("RGB", (1654, 2339), "white")
    draw = ImageDraw.Draw(image)
    for number, line in enumerate(lines):
        draw.text((120, 200 + number * 90), line, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF", resolution=200)
    path.write_bytes(buffer.getvalue())


@needs_ocr
def test_image_page_is_recognized_and_cached(tmp_path: Path) -> None:
    try:
        _pdf_with_image_page(tmp_path / "scan.pdf", [
            "Моменты затяжки резьбовых соединений",
            "Болт крепления шкива 240 Н·м",
            "Рис. 3. Схема затяжки болтов.",
        ])
    except OSError:
        pytest.skip("нет шрифта DejaVu для тестовой картинки")

    parsed = ManualParser(tmp_path).parse("scan", "scan.pdf")
    page = parsed.pages[0]
    assert page.ocr
    assert "Моменты затяжки" in page.text and "240" in page.text
    assert [figure.number for figure in page.figures] == ["3"]

    # Результат сохранён: новый разборщик читает его с диска, а не распознаёт заново.
    stored = tmp_path / "parsed" / "scan.json"
    edited = parsed.model_copy(deep=True)
    edited.pages[0].text = "из сохранённого файла"
    stored.write_text(edited.model_dump_json(), encoding="utf-8")
    assert ManualParser(tmp_path).parse("scan", "scan.pdf").pages[0].text == "из сохранённого файла"

    # Изменился PDF — сохранённый разбор больше не годится.
    _pdf_with_image_page(tmp_path / "scan.pdf", ["Совсем другой текст страницы"])
    assert "другой текст" in ManualParser(tmp_path).parse("scan", "scan.pdf").pages[0].text


def test_fragmented_text_layer_is_detected_and_tables_are_kept() -> None:
    """Порезанный слой отличается от таблицы с короткими ячейками по доле знакомых слов."""
    from mechanic.manuals.parsing import better_than_layer, looks_fragmented, vocabulary

    prose = "Натяжение ремня привода генератора проверяют нажатием на середину ветви усилием сорок ньютонов.\n" * 40
    known = vocabulary([prose] * 10 + ["Головка цилиндров крепится болтами, клапаны установлены в направляющие втулки.\n" * 40])
    assert len(known) < 300  # маленький словарь: решает длина распознанного текста
    broken = "\n".join(["илиндр", "ров для", "ги", "уатаци", "линдро", "оложен"] * 10)
    table = "\n".join(["Натяжение", "ремня", "генератора", "40", "Н", "привода"] * 10)
    assert looks_fragmented(broken) and looks_fragmented(table) and not looks_fragmented(prose)

    import mechanic.manuals.parsing as parsing
    big = known | {f"слово{number}" for number in range(400)}
    recognized = "Натяжение ремня привода генератора проверяют нажатием на середину ветви"
    assert parsing.known_share(broken, big) < 0.2 < 0.8 < parsing.known_share(table, big)
    assert better_than_layer(recognized, broken, big)
    assert not better_than_layer(recognized, table, big)
