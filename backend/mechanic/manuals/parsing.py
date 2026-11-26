"""Разбор PDF руководств: текст страниц, распознавание страниц-картинок, рисунки.

Из каждой страницы берётся текстовый слой. Страница отрисовывается и
распознаётся Tesseract'ом в двух случаях. Первый: текста почти нет — это
изображение (скан, чертёж, таблица-картинка). Второй: текстовый слой испорчен —
порезан на обрывки по несколько символов («илиндров», «ров для ги»), как бывает
у сканов с плохо наложенным текстом. Распознанный текст заменяет слой, только
если в нём заметно больше слов, знакомых по здоровым страницам документа. Подписи рисунков («Рис. 12. Схема…»)
находятся в тексте страницы и запоминаются вместе с номером страницы: по ним
агент может найти рисунок и назвать механику страницу, где на него посмотреть.

Разбор медленный (распознавание — секунды на страницу), поэтому результат
сохраняется рядом с PDF в `parsed/<id>.json` и переиспользуется, пока не
изменился сам файл. Tesseract с русским языком ставится в образ бэкенда; без него
страницы-картинки остаются без текста.

На диске хранится текст как он извлечён. При загрузке он чистится (`clean_page`):
склеиваются слова, разорванные переносом («провер\\x02ке»), знаки шрифта Symbol из
частной области Unicode заменяются настоящими (°, ±, ⌀, ·), разделяются склеенные
ячейки таблиц («цилиндровЗаменить»), из распознанного текста выбрасываются строки-мусор
(так Tesseract читает чертежи и графики). Правила чистки можно менять без повторного
распознавания; после их изменения пересобирается индекс (`CLEANUP_VERSION`).

Формат подписей подобран по типовым руководствам и проверен на тестовом PDF.
На руководствах заказчика его нужно перепроверить.
"""

import functools
import hashlib
import io
import re
import shutil
import statistics
import subprocess
from pathlib import Path

import pypdfium2 as pdfium
from pydantic import BaseModel

from mechanic.domain import FigureRef
from mechanic.manuals.language import is_dictionary_word

# Меняется при изменении правил разбора: сохранённые результаты старой версии пересобираются.
PARSER_VERSION = 2
# Меняется при изменении правил чистки текста: индекс нужно пересобрать.
CLEANUP_VERSION = 1

# Страница с меньшим количеством текста после разбора считается страницей без текста.
MIN_PAGE_CHARS = 40
# Если в текстовом слое меньше символов, страницу пробуем распознать: вероятно, почти вся она — изображение.
SPARSE_PAGE_CHARS = 200

# Признак порезанного текстового слоя: строк много, а типичная строка — несколько символов.
FRAGMENTED_MIN_LINES = 30
FRAGMENTED_MEDIAN_LINE_CHARS = 15
# Страница с такими строками считается здоровой: из её слов собирается словарь документа.
HEALTHY_MEDIAN_LINE_CHARS = 30
# Насколько доля знакомых слов в распознанном тексте должна превышать долю в текстовом слое.
# Таблица с короткими ячейками тоже состоит из коротких строк, но слова в ней целые: её слой остаётся.
OCR_GAIN = 0.15
# Словарь меньше этого ненадёжен (весь документ испорчен): тогда порезанный слой заменяется распознанным.
MIN_VOCABULARY = 300

OCR_DPI = 300
OCR_LANGUAGES = ("rus", "eng")
# Режим разметки Tesseract: 4 — одна колонка текста разного размера. Строка таблицы остаётся
# строкой: название и значение не разъезжаются. Режим 6 на таблице с рамками терял строки.
OCR_PAGE_SEGMENTATION = "4"
OCR_TIMEOUT_SECONDS = 120

# Подпись рисунка — строка, которая начинается с «Рис. 12» или «Рисунок 2.14».
_CAPTION = re.compile(r"^(?:Рис\.|Рисунок)\s*(\d+(?:[.\-]\d+)*)\s*[.:—–-]?\s*(.*)$", re.IGNORECASE)
# Упоминание рисунка в тексте: «см. рис. 12», «на рисунке 2.14».
_REFERENCE = re.compile(r"\bрис(?:\.|ун[а-я]+)\s*(\d+(?:[.\-]\d+)*)", re.IGNORECASE)
# Строка расшифровки позиций под рисунком: «1 — шкив; 2 — ремень».
_LEGEND = re.compile(r"^\d+\s*[—–-]\s*\S")
# Слово для оценки качества текста: от пяти букв, короткие обрывки случайно совпадают с настоящими словами.
_WORD = re.compile(r"[а-яёa-z]{5,}", re.IGNORECASE)
CAPTION_MAX_CHARS = 300
CAPTION_MAX_EXTRA_LINES = 4

# Знаки шрифта Symbol: PDF кладёт их в частную область Unicode, код знака + U+F000.
_SYMBOL_FONT_CHARS = {
    0x2B: "+", 0x2D: "−", 0x3C: "<", 0x3D: "=", 0x3E: ">",
    0x44: "Δ", 0x57: "Ω", 0x61: "α", 0x62: "β", 0x64: "δ", 0x6C: "λ", 0x6D: "μ", 0x70: "π", 0x72: "ρ",
    0xA2: "′", 0xA3: "≤", 0xA5: "∞", 0xAE: "→", 0xB0: "°", 0xB1: "±", 0xB2: "″", 0xB3: "≥", 0xB4: "×",
    0xB7: "•", 0xB8: "÷", 0xB9: "≠", 0xBB: "≈", 0xBC: "…", 0xC6: "⌀", 0xD6: "√", 0xD7: "·",
}
# Остальные знаки этой области в руководствах — оформление (части скобок, рамки): заменяются пробелом.
_SYMBOL_FONT = {code: " " for code in range(0xF000, 0xF100)} | {
    0xF000 + code: char for code, char in _SYMBOL_FONT_CHARS.items()
}
# Перенос внутри слова: pdfium отдаёт его символом U+0002 и уже склеивает части («провер\x02ке»).
_HYPHENATION = re.compile(r"(?<=[а-яёa-z])[\x02\xad](?=[а-яёa-z])")
# Перенос с дефисом в конце строки (бывает в распознанном тексте): «голов-\nкой».
_LINE_END_HYPHENATION = re.compile(r"(?<=[а-яё])-\n(?=[а-яё])")
# Склеенные ячейки таблицы: «цилиндровЗаменить», «карбюратораПроверить».
_GLUED_CELLS = re.compile(r"(?<=[а-яё]{3})(?=[А-ЯЁ][а-яё])")
# Латиница, которую Tesseract ставит вместо кириллицы в частых обозначениях.
_OCR_FIXES = ((re.compile(r"\bPuc\."), "Рис."), (re.compile(r"\bH\s?[-·.]\s?[mM]\b"), "Н·м"))
# Распознанная строка остаётся, если в ней достаточно настоящих слов и чисел.
_OCR_TOKEN = re.compile(r"[^\W\d_]+|\d+(?:[.,]\d+)*")
OCR_LINE_MIN_SHARE = 0.6
OCR_LINE_MIN_CHARS = 3
# Короткие слова, которые словарь не проверит надёжно: предлоги, единицы, сокращения руководств.
_OCR_SHORT_WORDS = frozenset("""
в во на с со по до от и а к о у за из не для при без или под над то же
мм см м кг г л ч мин об квт нм н кгс мпа кпа бар атм мкм шт рис табл то ямз змз гост тнвд грм вмт нмт
""".split())


class ParsedPage(BaseModel):
    """Страница руководства после разбора."""

    page: int
    text: str
    # Текст получен распознаванием изображения, а не из текстового слоя.
    ocr: bool = False
    figures: list[FigureRef] = []

    @property
    def searchable(self) -> bool:
        """На странице есть что искать: текст или хотя бы подпись рисунка («Рис. 1. Разрез двигателя»)."""
        return len(self.text) >= MIN_PAGE_CHARS or bool(self.figures)


class ParsedDocument(BaseModel):
    """Разобранное руководство. Хранится в parsed/<id>.json."""

    source_sha256: str
    parser_version: int
    # Был ли доступен Tesseract: разбор без него повторяется, когда он появится.
    ocr_available: bool
    pages: list[ParsedPage]

    def page(self, number: int) -> ParsedPage | None:
        return self.pages[number - 1] if 1 <= number <= len(self.pages) else None

    def figures(self) -> dict[str, FigureRef]:
        """Рисунки документа по номеру. При повторе номера остаётся первый."""
        found: dict[str, FigureRef] = {}
        for page in self.pages:
            for figure in page.figures:
                found.setdefault(figure.number, figure)
        return found


def normalize(raw: str) -> str:
    """Текст с нормализованными пробелами и без пустых строк."""
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in raw.replace("\r", "\n").split("\n")]
    return "\n".join(line for line in lines if line)


def find_figures(text: str, page: int) -> list[FigureRef]:
    """Подписи рисунков на странице: номер и подпись с расшифровкой позиций."""
    lines = text.split("\n")
    figures: list[FigureRef] = []
    for index, line in enumerate(lines):
        match = _CAPTION.match(line)
        if match is None:
            continue
        caption = match.group(2).strip()
        # Подпись может продолжаться на следующих строках, под ней бывает расшифровка позиций.
        for extra in lines[index + 1:index + 1 + CAPTION_MAX_EXTRA_LINES]:
            if _CAPTION.match(extra) or len(caption) + len(extra) > CAPTION_MAX_CHARS:
                break
            if caption.endswith(".") and not _LEGEND.match(extra):
                break
            caption = f"{caption} {extra}".strip()
        figures.append(FigureRef(number=match.group(1), caption=caption, page=page))
    return figures


def clean_text(text: str) -> str:
    """Исправить то, что ломается при извлечении текста из PDF: переносы, знаки шрифта Symbol,
    склеенные ячейки таблиц."""
    text = text.translate(_SYMBOL_FONT)
    text = _HYPHENATION.sub("", text).replace("\x02", "-").replace("\xad", "")
    text = _LINE_END_HYPHENATION.sub("", text)
    text = _GLUED_CELLS.sub(" ", text)
    return normalize(text)


def _ocr_token_ok(token: str, document_words: frozenset[str]) -> bool:
    if token[0].isdigit():
        return True
    lowered = token.lower()
    if len(lowered) <= 3:
        return lowered in _OCR_SHORT_WORDS
    # Технические слова («рассухаривание») словарь не знает, а текст руководства знает.
    return lowered in document_words or is_dictionary_word(lowered)


def drop_noise_lines(text: str, document_words: frozenset[str] = frozenset()) -> str:
    """Убрать из распознанного текста строки-мусор: так Tesseract читает линии чертежа и
    оси графика («ken Hm М.», «UUU dha ae»). Подписи рисунков и расшифровки позиций
    остаются всегда, строки с настоящими словами и числами — тоже."""
    for pattern, replacement in _OCR_FIXES:
        text = pattern.sub(replacement, text)
    kept: list[str] = []
    for line in text.split("\n"):
        if _CAPTION.match(line) or _LEGEND.match(line):
            kept.append(line)
            continue
        tokens = _OCR_TOKEN.findall(line)
        total = sum(len(token) for token in tokens)
        good = sum(len(token) for token in tokens if _ocr_token_ok(token, document_words))
        if good >= OCR_LINE_MIN_CHARS and good >= OCR_LINE_MIN_SHARE * total:
            kept.append(line)
    return "\n".join(kept)


def clean_page(page: "ParsedPage", document_words: frozenset[str] = frozenset()) -> "ParsedPage":
    """Страница после чистки, с подписями рисунков, найденными в очищенном тексте.

    document_words — слова текстового слоя этого руководства: по ним распознанная строка
    признаётся настоящей, даже если слов нет в словаре русского языка.
    """
    text = clean_text(page.text)
    if page.ocr:
        text = drop_noise_lines(text, document_words)
    return page.model_copy(update={"text": text, "figures": find_figures(text, page.page)})


def layer_words(pages: list["ParsedPage"]) -> frozenset[str]:
    """Слова текстового слоя документа (не распознанных страниц) в нижнем регистре."""
    return frozenset(word for page in pages if not page.ocr for word in words(clean_text(page.text)))


def referenced_figures(text: str) -> list[str]:
    """Номера рисунков, упомянутых в тексте, в порядке появления и без повторов."""
    return list(dict.fromkeys(match.group(1) for match in _REFERENCE.finditer(text)))


def median_line_chars(text: str) -> float:
    lines = text.split("\n") if text else []
    return statistics.median(len(line) for line in lines) if lines else 0.0


def looks_fragmented(text: str) -> bool:
    """Текстовый слой порезан на обрывки: строк много, типичная строка — несколько символов."""
    return text.count("\n") + 1 >= FRAGMENTED_MIN_LINES and median_line_chars(text) < FRAGMENTED_MEDIAN_LINE_CHARS


def words(text: str) -> list[str]:
    return [word.lower() for word in _WORD.findall(text)]


def vocabulary(texts: list[str]) -> set[str]:
    """Слова здоровых страниц документа: с ними сравнивается сомнительный текст."""
    known: set[str] = set()
    for text in texts:
        if median_line_chars(text) >= HEALTHY_MEDIAN_LINE_CHARS:
            known.update(words(text))
    return known


def known_share(text: str, known: set[str]) -> float:
    """Доля слов текста, которые встречаются на здоровых страницах документа."""
    found = words(text)
    return sum(word in known for word in found) / len(found) if found else 0.0


def better_than_layer(ocr_text: str, layer_text: str, known: set[str]) -> bool:
    """Стоит ли заменить порезанный текстовый слой распознанным текстом."""
    if len(known) < MIN_VOCABULARY:
        return len(ocr_text) >= len(layer_text) / 2
    return known_share(ocr_text, known) > known_share(layer_text, known) + OCR_GAIN


@functools.cache
def ocr_available() -> bool:
    """Есть ли Tesseract с нужными языками. Без русского он выдаёт латинскую кашу, это хуже пустой страницы."""
    if shutil.which("tesseract") is None:
        return False
    listed = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=False)
    installed = set(listed.stdout.split())
    return all(language in installed for language in OCR_LANGUAGES)


def recognize(page: pdfium.PdfPage) -> str:
    """Распознать текст на отрисованной странице. Пустая строка — текста нет или распознать не удалось."""
    image = page.render(scale=OCR_DPI / 72, grayscale=True).to_pil()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    try:
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "+".join(OCR_LANGUAGES), "--psm", OCR_PAGE_SEGMENTATION],
            input=buffer.getvalue(), capture_output=True, timeout=OCR_TIMEOUT_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired:
        return ""
    if result.returncode != 0:
        return ""
    return normalize(result.stdout.decode("utf-8", errors="replace"))


def parse_pdf(file: Path, *, use_ocr: bool) -> list[ParsedPage]:
    """Разобрать PDF постранично: текст, при необходимости распознавание, рисунки."""
    pdf = pdfium.PdfDocument(file)
    try:
        layers = [normalize(pdf[index].get_textpage().get_text_bounded()) for index in range(len(pdf))]
        known = vocabulary(layers)
        pages: list[ParsedPage] = []
        for index, text in enumerate(layers):
            number = index + 1
            recognized = False
            if use_ocr and len(text) < SPARSE_PAGE_CHARS:
                ocr_text = recognize(pdf[index])
                # Распознанное берём, только если оно полнее текстового слоя.
                if len(ocr_text) > len(text):
                    text, recognized = ocr_text, True
            elif use_ocr and looks_fragmented(text):
                ocr_text = recognize(pdf[index])
                if better_than_layer(ocr_text, text, known):
                    text, recognized = ocr_text, True
            pages.append(ParsedPage(page=number, text=text, ocr=recognized, figures=find_figures(text, number)))
        return pages
    finally:
        pdf.close()


class ManualParser:
    """Разбирает руководства и хранит результат: в памяти и в `parsed/<id>.json`."""

    def __init__(self, manuals_dir: Path) -> None:
        self._manuals_dir = manuals_dir
        self._parsed_dir = manuals_dir / "parsed"
        self._documents: dict[str, ParsedDocument] = {}

    def parse(self, document_id: str, file_name: str) -> ParsedDocument:
        """Разобранное руководство с очищенным текстом. Разбирает заново, только если изменился PDF
        или правила разбора; правила чистки применяются к сохранённому разбору."""
        cached = self._documents.get(document_id)
        if cached is not None:
            return cached
        file = self._manuals_dir / file_name
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        use_ocr = ocr_available()
        stored = self._parsed_dir / f"{document_id}.json"
        parsed: ParsedDocument | None = None
        if stored.exists():
            candidate = ParsedDocument.model_validate_json(stored.read_text(encoding="utf-8"))
            fresh = candidate.source_sha256 == digest and candidate.parser_version == PARSER_VERSION
            # Разбор без распознавания неполон: повторяем, если теперь Tesseract есть.
            if fresh and (candidate.ocr_available or not use_ocr):
                parsed = candidate
        if parsed is None:
            parsed = ParsedDocument(
                source_sha256=digest, parser_version=PARSER_VERSION, ocr_available=use_ocr,
                pages=parse_pdf(file, use_ocr=use_ocr),
            )
            self._parsed_dir.mkdir(parents=True, exist_ok=True)
            stored.write_text(parsed.model_dump_json(indent=1), encoding="utf-8")
        known = layer_words(parsed.pages)
        cleaned = parsed.model_copy(update={"pages": [clean_page(page, known) for page in parsed.pages]})
        self._documents[document_id] = cleaned
        return cleaned
