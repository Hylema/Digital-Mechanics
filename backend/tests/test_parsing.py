"""Разбор руководств: подписи рисунков, ссылки на рисунки, распознавание страниц-картинок,
повёрнутые таблицы, колонтитулы."""

import hashlib
import io
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFont

from mechanic.domain import FigureRef, ManualFragment
from mechanic.manuals.parsing import (
    PARSER_VERSION,
    ManualDocument,
    ManualParser,
    ParsedDocument,
    ParsedPage,
    drop_page_furniture,
    find_figures,
    ocr_available,
    referenced_figures,
    rotated_layer,
)
from mechanic.manuals.records import fragment_figures
from mechanic.storage.chats import ChatSession

needs_ocr = pytest.mark.skipif(not ocr_available(), reason="нет Tesseract с русским языком (есть в образе бэкенда)")


def scan(file: str) -> ManualDocument:
    return ManualDocument(id="scan", title="Скан", file=file, engines=["ЯМЗ-236М2"], boilerplate=[])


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


def test_repeated_figure_number_resolves_to_the_nearest_figure() -> None:
    """В руководстве из модулей данных у каждого модуля свой «Рисунок 1»: ссылка — на ближайший."""
    first = FigureRef(number="1", caption="Блок цилиндров.", page=3)
    second = FigureRef(number="1", caption="Головка цилиндров.", page=10)
    parsed = ParsedDocument(
        source_sha256="x", parser_version=PARSER_VERSION, ocr_available=True,
        pages=[ParsedPage(page=number, text="", figures=[figure for figure in (first, second) if figure.page == number])
               for number in range(1, 13)],
    )
    assert parsed.figure("1", 4) == first
    assert parsed.figure("1", 11) == second
    # Посередине — предыдущий: текст обычно ссылается на рисунок, который уже был.
    assert parsed.figure("1", 6) == first and parsed.figure("1", 7) == second
    assert parsed.figure("2", 4) is None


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

    parsed = ManualParser(tmp_path).parse(scan("scan.pdf"))
    page = parsed.pages[0]
    assert page.ocr
    assert "Моменты затяжки" in page.text and "240" in page.text
    assert [figure.number for figure in page.figures] == ["3"]

    # Результат сохранён: новый разборщик читает его с диска, а не распознаёт заново.
    stored = tmp_path / "parsed" / "scan.json"
    edited = parsed.model_copy(deep=True)
    edited.pages[0].text = "из сохранённого файла"
    stored.write_text(edited.model_dump_json(), encoding="utf-8")
    assert ManualParser(tmp_path).parse(scan("scan.pdf")).pages[0].text == "из сохранённого файла"

    # Изменился PDF — сохранённый разбор больше не годится.
    _pdf_with_image_page(tmp_path / "scan.pdf", ["Совсем другой текст страницы"])
    assert "другой текст" in ManualParser(tmp_path).parse(scan("scan.pdf")).pages[0].text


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


def test_recognized_text_survives_a_new_parser_version_without_tesseract(tmp_path: Path) -> None:
    """Правила разбора сменились: распознанный текст страницы-картинки берётся из прошлого разбора того же файла."""
    image = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(image).rectangle((200, 300, 1000, 900), outline="black", width=8)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF", resolution=150)
    (tmp_path / "scan.pdf").write_bytes(buffer.getvalue())
    recognized = "Моменты затяжки резьбовых соединений головки цилиндров"
    (tmp_path / "parsed").mkdir()
    (tmp_path / "parsed" / "scan.json").write_text(ParsedDocument(
        source_sha256=hashlib.sha256(buffer.getvalue()).hexdigest(), parser_version=PARSER_VERSION - 1,
        ocr_available=True, pages=[ParsedPage(page=1, text=recognized, ocr=True)],
    ).model_dump_json(), encoding="utf-8")

    parsed = ManualParser(tmp_path).parse(scan("scan.pdf"))
    assert parsed.parser_version == PARSER_VERSION and parsed.ocr_available
    assert parsed.pages[0].ocr and parsed.pages[0].text == recognized


def test_rotated_table_is_rebuilt_line_by_line(tmp_path: Path) -> None:
    """Таблица, положенная на бок: pdfium отдаёт её знаки вперемешку, а строки собираются по положению знаков."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    rows = ["Oil pressure valve 700-800 kPa", "Bypass valve opening 180-230 kPa", "Valve clearance cold 0.25 mm",
            "Fuel pump order 1-4-2-5-3-6"]
    with pdf.rotation(90, x=105, y=148):
        for number, row in enumerate(rows):
            pdf.text(40, 120 + number * 9, row)
    pdf.output(str(tmp_path / "rotated.pdf"))

    document = pdfium.PdfDocument(tmp_path / "rotated.pdf")
    try:
        rebuilt = rotated_layer(document[0])
    finally:
        document.close()
    assert rebuilt is not None
    assert rebuilt.split("\n") == rows


def test_upright_page_is_left_to_pdfium(tmp_path: Path) -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    pdf.text(20, 30, "Ordinary upright text of a normal page with enough characters")
    pdf.output(str(tmp_path / "upright.pdf"))
    document = pdfium.PdfDocument(tmp_path / "upright.pdf")
    try:
        assert rotated_layer(document[0]) is None
    finally:
        document.close()


def test_running_headers_and_template_lines_are_dropped() -> None:
    def body(number: int) -> list[str]:
        """Строки текста, свои на каждой странице: буквы, а не цифры, отличают их от колонтитула."""
        return [f"Текст {chr(0x430 + number)}{chr(0x430 + shift)} страницы" for shift in range(24)]

    pages = [
        ParsedPage(page=number, text="\n".join([
            "Руководство по ремонту двигателей ЯМЗ-536",
            f"{number}",
            *body(number)[:12],
            "Нет условий",
            "Руководство по ремонту двигателей ЯМЗ-536" if number == 5 else "Момент затяжки болтов 73,54 Н·м",
            *body(number)[12:],
            f"Страница {number}",
        ]))
        for number in range(1, 26)
    ]
    cleaned = drop_page_furniture(pages, ["Нет условий"])
    lines = cleaned[4].text.split("\n")
    # Колонтитул у края страницы и «Страница N» с меняющимся номером убраны, номер страницы без букв остался.
    assert lines[0] == "5" and lines[-1] == body(5)[-1]
    # Та же строка в середине страницы — не колонтитул; строка шаблона документа убрана везде.
    assert "Руководство по ремонту двигателей ЯМЗ-536" in lines
    assert "Нет условий" not in lines and "Момент затяжки болтов 73,54 Н·м" in cleaned[3].text.split("\n")
    # В коротком документе повторы случайны: колонтитулы не ищутся.
    assert drop_page_furniture(pages[:5], [])[0].text == pages[0].text
