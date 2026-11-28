"""Разбор PDF руководств: текст страниц, распознавание страниц-картинок, рисунки.

Из каждой страницы берётся текстовый слой. Страница отрисовывается и
распознаётся Tesseract'ом в двух случаях. Первый: текста почти нет — это
изображение (скан, чертёж, таблица-картинка). Второй: текстовый слой испорчен —
порезан на обрывки по несколько символов («илиндров», «ров для ги»), как бывает
у сканов с плохо наложенным текстом. Распознанный текст заменяет слой, только
если в нём заметно больше слов, знакомых по здоровым страницам документа. Подписи рисунков («Рис. 12. Схема…»)
находятся в тексте страницы и запоминаются вместе с номером страницы: по ним
агент может найти рисунок и назвать механику страницу, где на него посмотреть.

Страница, где текст повёрнут (таблица, положенная на бок: карты дефектации,
технические характеристики), собирается заново из знаков текстового слоя: pdfium
отдаёт такие знаки вперемешку («мер Но ат фек де» вместо «Номер дефекта»), хотя
сами знаки и их места на странице верные. Знаки раскладываются в строки по
положению в повёрнутой системе координат (`rotated_layer`).

Разбор медленный (распознавание — секунды на страницу), поэтому результат
сохраняется рядом с PDF в `parsed/<id>.json` и переиспользуется, пока не
изменился сам файл. Распознанный текст зависит только от изображения страницы:
при смене правил разбора он берётся из прошлого разбора того же файла, Tesseract
для этого не нужен. Tesseract с русским языком ставится в образ бэкенда; без него
новые страницы-картинки остаются без текста.

На диске хранится текст как он извлечён. При загрузке он чистится (`clean_page`):
склеиваются слова, разорванные переносом («провер\\x02ке»), знаки шрифта Symbol из
частной области Unicode заменяются настоящими (°, ±, ⌀, ·), разделяются склеенные
ячейки таблиц («цилиндровЗаменить»), из распознанного текста выбрасываются строки-мусор
(так Tesseract читает чертежи и графики). Затем из всего документа убираются колонтитулы
(`drop_page_furniture`): строки у верхнего и нижнего края страницы, которые повторяются
на многих страницах («Руководство по ремонту двигателей ЯМЗ-536, ЯМЗ-5361…», «Страница 4»).
Шапки таблиц в середине страницы остаются: без них числа строк таблицы ничего не значат.
Служебные строки шаблона документа (у руководства ЯМЗ-536 по ремонту — пустые разделы
«Требуемые условия — Нет условий») перечислены в manifest.json и тоже убираются. Правила
чистки можно менять без повторного распознавания; после их изменения пересобирается
индекс (`CLEANUP_VERSION`).
"""

import ctypes
import functools
import hashlib
import io
import json
import math
import re
import shutil
import statistics
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pydantic import BaseModel, TypeAdapter

from mechanic.domain import FigureRef
from mechanic.manuals.language import is_dictionary_word

# Меняется при изменении правил разбора: сохранённые результаты старой версии пересобираются.
PARSER_VERSION = 3
# Меняется при изменении правил чистки текста: индекс нужно пересобрать.
CLEANUP_VERSION = 2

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

# Страница повёрнута, если повёрнута такая доля её знаков: таблица положена на бок.
ROTATED_MIN_SHARE = 0.5
# Собранный заново текст повёрнутой страницы берётся, если знакомых слов в нём не меньше, чем в
# тексте pdfium, с таким допуском: строки таблицы в нём собраны целиком, а не по колонкам.
ROTATED_SHARE_TOLERANCE = 0.05
# Знаки одной строки: их опорные точки расходятся поперёк строки меньше чем на такую долю кегля.
LINE_BASELINE_TOLERANCE = 0.4
# Между знаками строки пробел, если зазор между ними больше обычного зазора между буквами этой строки
# на такую долю высоты знака. Рамки знаков бывают плотными (векторный PDF: между буквами виден зазор)
# и широкими (слой скана: буквы вплотную), поэтому зазор между буквами берётся по самой строке.
WORD_GAP = 0.3
# Колонтитул: строка среди первых и последних строк страницы, которая так же стоит у края на такой
# доле страниц документа. В коротком документе повторы случайны: колонтитулы не ищутся.
FURNITURE_TOP_LINES = 3
FURNITURE_BOTTOM_LINES = 8
FURNITURE_PAGE_SHARE = 0.2
FURNITURE_MIN_PAGES = 20


class ManualDocument(BaseModel):
    """Руководство из manifest.json.

    boilerplate — служебные строки шаблона документа, которые ничего не сообщают («Нет условий»,
    «Наименование Модуль данных»): из текста убираются. Цифры в них не сравниваются.
    """

    id: str
    title: str
    file: str
    engines: list[str]
    boilerplate: list[str]


def load_manifest(manuals_dir: Path) -> list[ManualDocument]:
    manifest = manuals_dir / "manifest.json"
    if not manifest.exists():
        return []
    return TypeAdapter(list[ManualDocument]).validate_python(json.loads(manifest.read_text(encoding="utf-8")))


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

    def figures(self) -> list[FigureRef]:
        """Все рисунки документа по порядку страниц."""
        return [figure for page in self.pages for figure in page.figures]

    def figure(self, number: str, page: int) -> FigureRef | None:
        """Рисунок с этим номером, на который ссылается текст страницы page: ближайший к ней.

        Номера рисунков повторяются: в руководстве из модулей данных у каждого модуля свой
        «Рисунок 1». Поэтому берётся рисунок на этой же странице, иначе ближайший, при равном
        расстоянии — предыдущий: текст обычно ссылается на рисунок, который уже был.
        """
        found = [figure for figure in self.figures() if figure.number == number]
        return min(found, key=lambda figure: (abs(figure.page - page), figure.page > page)) if found else None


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


def furniture_key(line: str) -> str:
    """Строка без цифр, регистра и знаков: «Страница 4» и «Страница 5» — одна и та же строка колонтитула."""
    return re.sub(r"[^a-zа-я]", "", line.lower().replace("ё", "е"))


def _edge_lines(count: int) -> set[int]:
    """Номера строк у верхнего и нижнего края страницы из count строк."""
    return set(range(min(FURNITURE_TOP_LINES, count))) | set(range(max(0, count - FURNITURE_BOTTOM_LINES), count))


def drop_page_furniture(pages: list["ParsedPage"], boilerplate: list[str]) -> list["ParsedPage"]:
    """Убрать колонтитулы и служебные строки шаблона документа (boilerplate из manifest.json).

    Колонтитул — строка у края страницы, которая у края же стоит на FURNITURE_PAGE_SHARE
    страниц документа. Та же строка в середине страницы остаётся: шапка таблицы на каждой
    карте дефектации объясняет, что значат числа строк. Строка без букв не колонтитул: номер
    страницы и числа таблицы остаются.
    """
    template = {furniture_key(line) for line in boilerplate}
    furniture: set[str] = set()
    if len(pages) >= FURNITURE_MIN_PAGES:
        pages_at_edge: dict[str, set[int]] = defaultdict(set)
        for page in pages:
            lines = page.text.split("\n")
            for number in _edge_lines(len(lines)):
                key = furniture_key(lines[number])
                if key:
                    pages_at_edge[key].add(page.page)
        furniture = {key for key, found in pages_at_edge.items() if len(found) >= FURNITURE_PAGE_SHARE * len(pages)}
    cleaned: list[ParsedPage] = []
    for page in pages:
        lines = page.text.split("\n")
        edge = _edge_lines(len(lines))
        kept = [
            line for number, line in enumerate(lines)
            if furniture_key(line) not in template and not (number in edge and furniture_key(line) in furniture)
        ]
        text = "\n".join(kept)
        cleaned.append(page.model_copy(update={"text": text, "figures": find_figures(text, page.page)}))
    return cleaned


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


@dataclass(frozen=True)
class _Glyph:
    """Знак текстового слоя: буква, поворот (четверти оборота), рамка, опорная точка и кегль."""

    char: str
    quarter: int
    left: float
    right: float
    bottom: float
    top: float
    x: float
    y: float
    size: float


def _glyphs(textpage: pdfium.PdfTextPage) -> list[_Glyph]:
    """Видимые знаки страницы. Пробелы pdfium расставляет сам и у повёрнутого текста неверно: их нет."""
    left, right, bottom, top, x, y = (ctypes.c_double() for _ in range(6))
    found: list[_Glyph] = []
    for index in range(textpage.count_chars()):
        code = pdfium_c.FPDFText_GetUnicode(textpage.raw, index)
        angle = pdfium_c.FPDFText_GetCharAngle(textpage.raw, index)
        if code <= 0x20 or code >= 0x110000 or angle < 0:
            continue
        pdfium_c.FPDFText_GetCharBox(
            textpage.raw, index, ctypes.byref(left), ctypes.byref(right), ctypes.byref(bottom), ctypes.byref(top),
        )
        pdfium_c.FPDFText_GetCharOrigin(textpage.raw, index, ctypes.byref(x), ctypes.byref(y))
        found.append(_Glyph(
            char=chr(code), quarter=round(math.degrees(angle) / 90) % 4, left=left.value, right=right.value,
            bottom=bottom.value, top=top.value, x=x.value, y=y.value,
            size=pdfium_c.FPDFText_GetFontSize(textpage.raw, index),
        ))
    return found


def _quarter_lines(glyphs: list[_Glyph], quarter: int) -> list[str]:
    """Строки из знаков одного поворота, сверху вниз, в системе координат, где эти строки горизонтальны.

    pdfium отсчитывает угол знака по часовой стрелке, поэтому направление строки — тот же угол
    против часовой. Знаки одной строки — с близкой опорной точкой поперёк строки. Пробел ставится
    там, где зазор между рамками соседних знаков больше обычного зазора в этой строке на WORD_GAP
    высоты знака. Знак, наложенный на такой же соседний (так бывает в слое скана: «единиццы»), пропускается.
    """
    angle = math.radians(-90 * quarter)
    along_x, along_y = math.cos(angle), math.sin(angle)
    up_x, up_y = -along_y, along_x
    # (поперёк строки, начало и конец вдоль строки, высота знака, кегль, знак)
    placed: list[tuple[float, float, float, float, float, str]] = []
    for glyph in glyphs:
        if glyph.quarter != quarter:
            continue
        corners = ((glyph.left, glyph.bottom), (glyph.left, glyph.top), (glyph.right, glyph.bottom), (glyph.right, glyph.top))
        along = [corner_x * along_x + corner_y * along_y for corner_x, corner_y in corners]
        across = [corner_x * up_x + corner_y * up_y for corner_x, corner_y in corners]
        placed.append((
            glyph.x * up_x + glyph.y * up_y, min(along), max(along), max(across) - min(across),
            max(glyph.size, 1.0), glyph.char,
        ))
    rows: list[list[tuple[float, float, float, float, float, str]]] = []
    for item in sorted(placed, key=lambda item: -item[0]):
        if rows and abs(rows[-1][0][0] - item[0]) < item[4] * LINE_BASELINE_TOLERANCE:
            rows[-1].append(item)
        else:
            rows.append([item])
    lines: list[str] = []
    for row in rows:
        ordered: list[tuple[float, float, float, float, float, str]] = []
        for item in sorted(row, key=lambda item: item[1]):
            previous = ordered[-1] if ordered else None
            if previous is not None and item[5] == previous[5] and item[1] < previous[1] + (item[2] - item[1]) / 2:
                continue
            ordered.append(item)
        gaps = [following[1] - previous[2] for previous, following in zip(ordered, ordered[1:])]
        letter_gap = max(statistics.median(gaps), 0.0) if gaps else 0.0
        height = statistics.median(item[3] for item in ordered)
        line = ordered[0][5]
        for gap, item in zip(gaps, ordered[1:]):
            if gap > letter_gap + height * WORD_GAP:
                line += " "
            line += item[5]
        lines.append(line)
    return lines


def rotated_layer(page: pdfium.PdfPage) -> str | None:
    """Текст страницы с повёрнутыми строками, собранный заново из знаков слоя: сначала строки
    основного поворота, потом остальные. None — повёрнутых знаков мало, текст pdfium верен."""
    textpage = page.get_textpage()
    try:
        glyphs = _glyphs(textpage)
    finally:
        textpage.close()
    quarters = Counter(glyph.quarter for glyph in glyphs)
    total = sum(quarters.values())
    if total < MIN_PAGE_CHARS or total - quarters[0] < ROTATED_MIN_SHARE * total:
        return None
    return normalize("\n".join(line for quarter, _count in quarters.most_common() for line in _quarter_lines(glyphs, quarter)))


def parse_pdf(file: Path, *, use_ocr: bool, recognized_before: dict[int, str]) -> list[ParsedPage]:
    """Разобрать PDF постранично: текст, повёрнутые страницы, при необходимости распознавание, рисунки.

    recognized_before — распознанный текст страниц из прошлого разбора того же файла: берётся
    вместо повторного распознавания. Без Tesseract и без прошлого разбора страница не распознаётся.
    """
    pdf = pdfium.PdfDocument(file)
    try:
        layers = [normalize(pdf[index].get_textpage().get_text_bounded()) for index in range(len(pdf))]
        known = vocabulary(layers)

        def recognized(index: int) -> str | None:
            if index + 1 in recognized_before:
                return recognized_before[index + 1]
            return recognize(pdf[index]) if use_ocr else None

        pages: list[ParsedPage] = []
        for index, layer in enumerate(layers):
            number = index + 1
            text, ocr = layer, False
            rotated = rotated_layer(pdf[index])
            if rotated is not None and known_share(rotated, known) >= known_share(layer, known) - ROTATED_SHARE_TOLERANCE:
                text = rotated
            if len(text) < SPARSE_PAGE_CHARS:
                ocr_text = recognized(index)
                # Распознанное берём, только если оно полнее текстового слоя.
                if ocr_text is not None and len(ocr_text) > len(text):
                    text, ocr = ocr_text, True
            elif looks_fragmented(text):
                ocr_text = recognized(index)
                if ocr_text is not None and better_than_layer(ocr_text, text, known):
                    text, ocr = ocr_text, True
            pages.append(ParsedPage(page=number, text=text, ocr=ocr, figures=find_figures(text, number)))
        return pages
    finally:
        pdf.close()


class ManualParser:
    """Разбирает руководства и хранит результат: в памяти и в `parsed/<id>.json`."""

    def __init__(self, manuals_dir: Path) -> None:
        self._manuals_dir = manuals_dir
        self._parsed_dir = manuals_dir / "parsed"
        self._documents: dict[str, ParsedDocument] = {}

    def parse(self, document: ManualDocument) -> ParsedDocument:
        """Разобранное руководство с очищенным текстом. Разбирает заново, только если изменился PDF
        или правила разбора; правила чистки применяются к сохранённому разбору."""
        cached = self._documents.get(document.id)
        if cached is not None:
            return cached
        file = self._manuals_dir / document.file
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        use_ocr = ocr_available()
        stored = self._parsed_dir / f"{document.id}.json"
        parsed: ParsedDocument | None = None
        recognized_before: dict[int, str] = {}
        ocr_before = False
        if stored.exists():
            candidate = ParsedDocument.model_validate_json(stored.read_text(encoding="utf-8"))
            fresh = candidate.source_sha256 == digest and candidate.parser_version == PARSER_VERSION
            # Разбор без распознавания неполон: повторяем, если теперь Tesseract есть.
            if fresh and (candidate.ocr_available or not use_ocr):
                parsed = candidate
            elif candidate.source_sha256 == digest:
                recognized_before = {page.page: page.text for page in candidate.pages if page.ocr}
                ocr_before = candidate.ocr_available
        if parsed is None:
            parsed = ParsedDocument(
                source_sha256=digest, parser_version=PARSER_VERSION, ocr_available=use_ocr or ocr_before,
                pages=parse_pdf(file, use_ocr=use_ocr, recognized_before=recognized_before),
            )
            self._parsed_dir.mkdir(parents=True, exist_ok=True)
            stored.write_text(parsed.model_dump_json(indent=1), encoding="utf-8")
        known = layer_words(parsed.pages)
        pages = drop_page_furniture([clean_page(page, known) for page in parsed.pages], document.boilerplate)
        cleaned = parsed.model_copy(update={"pages": pages})
        self._documents[document.id] = cleaned
        return cleaned
