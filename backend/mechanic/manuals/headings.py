"""Раздел фрагмента: ближайший заголовок руководства, под которым он стоит.

Фрагмент из середины раздела не содержит его названия. Продолжение таблицы
неисправностей на следующей странице — это строки «причина — способ устранения» без
слов «двигатель перегревается», и ни поиск, ни реранкер не связывают такой фрагмент с
вопросом о перегреве. Поэтому каждой строке страницы сопоставляется последний заголовок
перед ней (или на ней), заголовок переносится со страницы на страницу, а фрагмент
получает заголовок своей первой строки с текстом: номер страницы и шапка таблицы
пропускаются, иначе фрагмент, начатый заголовком вверху страницы, получил бы заголовок
прошлой страницы.

Берётся один заголовок, а не цепочка «раздел / подраздел»: уровни заголовков по
оформлению с настоящей вложенностью совпадают не всегда, и цепочка обрастала
устаревшими заголовками («ПРИЛОЖЕНИЯ / … / РЕКОМЕНДУЕМЫЕ СМАЗКИ» у страницы о технике
безопасности). На эталоне цепочки ухудшили и отбор, и оценку.

Заголовок узнаётся по оформлению в PDF: строка крупнее основного текста или жирная.
Подряд идущие строки одного оформления — один заголовок («ТЕХНИЧЕСКАЯ» +
«ХАРАКТЕРИСТИКА»).

Заголовками не считаются:
- строки, которые встречаются на нескольких страницах: шапка таблицы («Причина
  неисправности — Способ устранения»), колонтитулы. Иначе продолжение таблицы получило
  бы заголовком свою шапку вместо названия неисправности; так же «Продолжение таблицы 3»;
- оформление, которое встречается только на одной странице: титульный лист;
- жирные абзацы длиннее нескольких строк: это выделенный текст, а не название;
- строки оглавления: с отточием или на странице, где «заголовков» слишком много.

В скане с текстовым слоем одного кегля оформления нет. Тогда заголовок — пронумерованная
строка «1 Общие сведения» или «2.3 Хранение ремонтного фонда»; «2.3.1 …» — уже пункт
текста. На распознанных страницах (OCR) оформления нет: действует заголовок предыдущих
страниц.

Бывает, что название раздела стоит колонтитулом вверху каждой его страницы: руководство
ЯМЗ-536 по ремонту собрано из модулей данных, и каждая страница модуля начинается с его
названия («Снятие гильз цилиндров»). Такая строка повторяется на нескольких страницах подряд
и по правилу выше заголовком не считалась бы. Если таких колонтитулов в документе больше, чем
заголовков по оформлению, разделы берутся из них (`_running_heads`): раздел — от первой
страницы с этим колонтитулом до первой страницы со следующим.

Число заголовков и способ их поиска печатает пересборка индекса.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from mechanic.domain import TocEntry
from mechanic.manuals.parsing import ParsedPage

# Меняется при изменении правил: от заголовков зависят вектора фрагментов, индекс пересобирается.
HEADINGS_VERSION = 3

# Строка крупнее основного текста во столько раз считается заголовком по кеглю.
LARGER_THAN_BODY = 1.1
BOLD_WEIGHT = 600
# Строка жирная, если жирных в ней не меньше такой доли знаков.
BOLD_SHARE = 0.6
# Заголовок не длиннее стольких строк и знаков: длиннее — выделенный абзац.
HEADING_MAX_LINES = 4
HEADING_MAX_CHARS = 200
HEADING_MIN_LETTERS = 3
# Строка, которая встречается на стольких страницах, — шапка таблицы или колонтитул.
REPEATED_PAGES = 3
# Страница, на которой столько заголовков, — оглавление.
TOC_MIN_HEADINGS = 10
# Если строк с оформлением заголовка в документе меньше, оформления нет: заголовки ищутся по нумерации.
MIN_STYLED_LINES = 20
# В названии пронумерованного раздела не меньше стольких букв: «2 ЯМЗ» — ячейка таблицы, а не раздел.
NUMBERED_MIN_LETTERS = 8
# Цифр в названии раздела меньше: строка с размерами и обозначениями — строка таблицы.
NUMBERED_MAX_DIGITS = 3
# Номер следующего раздела больше предыдущего не больше чем на столько: один раздел мог не распознаться.
NUMBERED_MAX_GAP = 2
# Колонтитул с названием раздела: не меньше такой доли страниц документа стоит в сериях подряд идущих
# страниц с одной и той же первой строкой.
RUNNING_HEAD_PAGE_SHARE = 0.5

_LETTER = re.compile(r"[^\W\d_]")
# Отточие оглавления: «ВВЕДЕНИЕ..........3».
_LEADER = re.compile(r"\.{4,}|…{2,}|(?:\. ){3,}")
_TABLE_CAPTION = re.compile(r"^(?:продолжение|окончание)\s+табл|^табл(?:ица|\.)\s*\d", re.IGNORECASE)
# «1 Общие сведения», «2.3 Хранение ремонтного фонда»: номер раздела или подраздела, затем название с заглавной.
_NUMBERED = re.compile(r"^(\d{1,2})(\.\d{1,2})?\.?\s+([А-ЯЁA-Z].*)$")
# Название не кончается как фраза текста: «Внимание! … пометить.», «Для замены элемента необходимо:».
_ENDS_LIKE_TEXT = re.compile(r"[.:;,!—–-]\s*$")
# Слово, разорванное переносом в узкой ячейке таблицы: «устра- нения».
_BROKEN_WORD = re.compile(r"[а-яё]- ")
# Признаки строки таблицы: пустая ячейка « - », «то же» кавычками, отточие, двоеточие перед значением.
# Карта дефектации «4 Износ канавок поршня: Набор щупов - - «» — строка таблицы, а не раздел 4.
_TABLE_CELLS = re.compile(r"\s[-–]\s|[«»…]|:\s")

# Вид заголовка: строки одного вида подряд — один заголовок. Для оформления — (−кегль, не жирный,
# не прописные), для нумерации — (глубина номера, 0, 0).
Rank = tuple[float, int, int]


@dataclass(frozen=True)
class LineStyle:
    """Оформление строки текстового слоя: основной кегль и жирность."""

    size: float
    bold: bool


@dataclass(frozen=True)
class DocumentStyles:
    """Оформление строк документа: по страницам, ключ строки → оформление; и кегль основного текста."""

    pages: list[dict[str, "LineStyle"]]
    body_size: float


class HeadingSource(StrEnum):
    """Как найдены заголовки документа."""

    STYLE = "по оформлению шрифта"
    NUMBERING = "по нумерации разделов"
    RUNNING_HEADS = "по колонтитулам с названием раздела"


@dataclass(frozen=True)
class DocumentSections:
    """Заголовок, действующий на каждой строке каждой страницы: `lines[страница - 1][строка]`."""

    lines: list[list[str]]
    # Строка с текстом, а не номер страницы, шапка таблицы или колонтитул: `content[страница - 1][строка]`.
    content: list[list[bool]]
    # Все заголовки документа по порядку: оглавление.
    entries: list[TocEntry]
    found_by: HeadingSource

    @property
    def headings(self) -> int:
        return len(self.entries)

    def chunk_section(self, page_index: int, start: int, end: int) -> str:
        """Раздел фрагмента из строк [start, end) страницы: заголовок его первой строки с текстом."""
        first = next((line for line in range(start, end) if self.content[page_index][line]), start)
        return self.lines[page_index][first]


@dataclass(frozen=True)
class _Block:
    page: int
    line: int
    text: str
    rank: Rank


def line_key(text: str) -> str:
    """Строка без регистра, пробелов и знаков. По нему строка оформления из PDF находит строку
    очищенного текста: чистка правит переносы, знаки шрифта и пробелы, но не буквы."""
    return re.sub(r"[^0-9a-zа-я]", "", text.lower().replace("ё", "е"))


def read_styles(file: Path) -> DocumentStyles:
    """Оформление строк текстового слоя PDF по страницам."""
    pdf = pdfium.PdfDocument(file)
    try:
        pages: list[dict[str, LineStyle]] = []
        sizes: Counter[float] = Counter()
        for index in range(len(pdf)):
            page_styles, page_sizes = _page_styles(pdf[index])
            pages.append(page_styles)
            sizes.update(page_sizes)
    finally:
        pdf.close()
    return DocumentStyles(pages=pages, body_size=sizes.most_common(1)[0][0] if sizes else 0.0)


def _page_styles(page: pdfium.PdfPage) -> tuple[dict[str, LineStyle], Counter[float]]:
    """Оформление строк страницы и число знаков каждого кегля. Строки разделяет сам pdfium (\\r\\n)."""
    textpage = page.get_textpage()
    styles: dict[str, LineStyle] = {}
    page_sizes: Counter[float] = Counter()
    chars: list[str] = []
    sizes: Counter[float] = Counter()
    bold = 0
    count = textpage.count_chars()
    # После последнего знака — условный перевод строки: закрывает последнюю строку.
    for index in range(count + 1):
        code = pdfium_c.FPDFText_GetUnicode(textpage.raw, index) if index < count else 0x0A
        char = chr(code) if 0 < code < 0x110000 else ""
        if char in ("\r", "\n"):
            key = line_key("".join(chars))
            if key and sizes:
                visible = sum(sizes.values())
                styles.setdefault(key, LineStyle(size=sizes.most_common(1)[0][0], bold=bold >= BOLD_SHARE * visible))
            page_sizes.update(sizes)
            chars, sizes, bold = [], Counter(), 0
            continue
        chars.append(char)
        if char.strip():
            sizes[round(pdfium_c.FPDFText_GetFontSize(textpage.raw, index) * 2) / 2] += 1
            bold += pdfium_c.FPDFText_GetFontWeight(textpage.raw, index) >= BOLD_WEIGHT
    textpage.close()
    page.close()
    return styles, page_sizes


def _letters(text: str) -> list[str]:
    return _LETTER.findall(text)


def _is_caps(text: str) -> bool:
    letters = _letters(text)
    return bool(letters) and all(letter.isupper() for letter in letters)


def _repeated_keys(page_lines: list[list[str]]) -> set[str]:
    """Строки, которые встречаются на нескольких страницах."""
    pages_of: dict[str, set[int]] = defaultdict(set)
    for page, lines in enumerate(page_lines):
        for line in lines:
            pages_of[line_key(line)].add(page)
    return {key for key, pages in pages_of.items() if len(pages) >= REPEATED_PAGES}


def _may_be_heading(line: str, repeated: set[str]) -> bool:
    return (
        len(_letters(line)) >= HEADING_MIN_LETTERS
        and not _LEADER.search(line)
        and not _TABLE_CAPTION.search(line)
        and line_key(line) not in repeated
    )


def _styled_candidates(
    pages: list[ParsedPage], page_lines: list[list[str]], styles: DocumentStyles, repeated: set[str],
) -> dict[tuple[int, int], Rank]:
    """Строки, оформленные как заголовок: крупнее основного текста или жирные."""
    found: dict[tuple[int, int], Rank] = {}
    for page, lines in enumerate(page_lines):
        if pages[page].ocr or page >= len(styles.pages):
            continue
        for number, line in enumerate(lines):
            style = styles.pages[page].get(line_key(line))
            if style is None or not _may_be_heading(line, repeated):
                continue
            if style.bold or style.size >= styles.body_size * LARGER_THAN_BODY:
                found[(page, number)] = (-style.size, int(not style.bold), int(not _is_caps(line)))
    return found


def _numbered_title(title: str) -> bool:
    """Похоже на название раздела, а не на ячейку таблицы («В Деформация поверхностей», «до устра- в
    преде-») или начало перечня («…не более:»)."""
    first_word = title.split()[0]
    return (
        len(_letters(title)) >= NUMBERED_MIN_LETTERS
        and len(_letters(first_word)) > 1
        and sum(char.isdigit() for char in title) < NUMBERED_MAX_DIGITS
        and not _BROKEN_WORD.search(title)
        and not _TABLE_CELLS.search(title)
        and not _ENDS_LIKE_TEXT.search(title)
    )


def _numbered_candidates(page_lines: list[list[str]], repeated: set[str]) -> dict[tuple[int, int], Rank]:
    """Пронумерованные разделы «1 Общие сведения» и подразделы «2.3 Хранение…».

    Номера настоящих разделов идут по порядку: раздел принимается, если его номер следует за
    предыдущим (допускается один пропущенный), подраздел — если он из текущего раздела и
    следует за предыдущим подразделом. Так отсеиваются пронумерованные строки таблиц и
    перечней («5 Шероховатость…»). Страницы оглавления пропускаются: на них номера тоже по порядку.
    """
    numbered: dict[tuple[int, int], tuple[int, int | None]] = {}
    for page, lines in enumerate(page_lines):
        for number, line in enumerate(lines):
            match = _NUMBERED.match(line)
            if match is None or not _may_be_heading(line, repeated) or not _numbered_title(match.group(3)):
                continue
            minor = int(match.group(2)[1:]) if match.group(2) else None
            numbered[(page, number)] = (int(match.group(1)), minor)
    per_page = Counter(page for page, _line in numbered)
    found: dict[tuple[int, int], Rank] = {}
    section, subsection = 0, 0
    for position in sorted(numbered):
        if per_page[position[0]] >= TOC_MIN_HEADINGS:
            continue
        major, minor = numbered[position]
        if minor is None and section < major <= section + NUMBERED_MAX_GAP:
            section, subsection = major, 0
            found[position] = (0.0, 0, 0)
        elif minor is not None and major == section and subsection < minor <= subsection + NUMBERED_MAX_GAP:
            subsection = minor
            found[position] = (1.0, 0, 0)
    return found


def _blocks(candidates: dict[tuple[int, int], Rank], page_lines: list[list[str]]) -> list[_Block]:
    """Склеить подряд идущие строки одного оформления в заголовки и отбросить слишком длинные."""
    blocks: list[_Block] = []
    current: list[tuple[int, int]] = []

    def close() -> None:
        if not current:
            return
        page, first = current[0]
        text = " ".join(page_lines[page][line] for _page, line in current)
        if len(current) <= HEADING_MAX_LINES and len(text) <= HEADING_MAX_CHARS and not _ENDS_LIKE_TEXT.search(text):
            blocks.append(_Block(page=page, line=first, text=text, rank=candidates[current[0]]))
        current.clear()

    for position in sorted(candidates):
        if current:
            page, line = current[-1]
            if position != (page, line + 1) or candidates[position] != candidates[current[0]]:
                close()
        current.append(position)
    close()
    return blocks


def _drop_noise(blocks: list[_Block]) -> list[_Block]:
    """Убрать оглавление и оформление титульного листа."""
    per_page = Counter(block.page for block in blocks)
    blocks = [block for block in blocks if per_page[block.page] < TOC_MIN_HEADINGS]
    pages_of_rank: dict[Rank, set[int]] = defaultdict(set)
    for block in blocks:
        pages_of_rank[block.rank].add(block.page)
    return [block for block in blocks if len(pages_of_rank[block.rank]) > 1]


def _is_content(line: str, repeated: set[str]) -> bool:
    """Строка с текстом страницы, а не номер страницы, шапка таблицы, «Продолжение таблицы» или колонтитул."""
    return (
        len(_letters(line)) >= HEADING_MIN_LETTERS
        and line_key(line) not in repeated
        and not _TABLE_CAPTION.search(line)
    )


def _text_lines(lines: list[str]) -> list[str]:
    """Строки страницы с буквами: номер страницы и числа таблиц пропускаются."""
    return [line for line in lines if len(_letters(line)) >= HEADING_MIN_LETTERS]


def _series_head(series: list[list[str]]) -> str:
    """Название раздела по строкам страниц одной серии (страницы с одной и той же первой строкой).

    Название бывает перенесено на вторую строку («Снятие натяжников ремня привода вентилятора и
    ремня привода» + «агрегатов, кронштейна промежуточного ролика»). Вторая строка — часть
    названия, если она одинакова на всех страницах серии, а у раздела из одной страницы — если
    ниже на ней название повторено заголовком.
    """
    first = series[0]
    head = first[0]
    seconds = {line_key(lines[1]) for lines in series if len(lines) > 1}
    if len(series) > 1 and len(seconds) == 1 and all(len(lines) > 1 for lines in series):
        return f"{head} {first[1]}"
    if len(series) == 1 and len(first) > 2 and line_key(first[2]) == line_key(head):
        return f"{head} {first[1]}"
    return head


def _running_heads(pages: list[ParsedPage], page_lines: list[list[str]]) -> dict[int, str]:
    """Колонтитул с названием раздела: номер страницы (с нуля) → название раздела, с первой страницы раздела.

    Колонтитул есть, если не меньше RUNNING_HEAD_PAGE_SHARE страниц стоят в сериях подряд идущих
    страниц с одной и той же первой строкой. Распознанные страницы (OCR) колонтитула не меняют.
    """
    texts = {page: _text_lines(lines) for page, lines in enumerate(page_lines) if not pages[page].ocr}
    keys = {page: line_key(lines[0]) for page, lines in texts.items() if lines}
    in_series = sum(1 for page, key in keys.items() if keys.get(page - 1) == key or keys.get(page + 1) == key)
    if in_series < RUNNING_HEAD_PAGE_SHARE * len(pages):
        return {}
    series: list[list[int]] = []
    for page in sorted(keys):
        if series and keys[series[-1][-1]] == keys[page] and series[-1][-1] == page - 1:
            series[-1].append(page)
        else:
            series.append([page])
    starts: dict[int, str] = {}
    previous = ""
    for pages_of_series in series:
        key = keys[pages_of_series[0]]
        if key != previous:
            starts[pages_of_series[0]] = _series_head([texts[page] for page in pages_of_series])
            previous = key
    return starts


def document_sections(pages: list[ParsedPage], styles: DocumentStyles) -> DocumentSections:
    """Заголовок, действующий на каждой строке очищенного текста каждой страницы."""
    page_lines = [page.text.split("\n") for page in pages]
    repeated = _repeated_keys(page_lines)
    content = [[_is_content(line, repeated) for line in lines] for lines in page_lines]
    candidates = _styled_candidates(pages, page_lines, styles, repeated)
    styled = len(candidates) >= MIN_STYLED_LINES
    if not styled:
        candidates = _numbered_candidates(page_lines, repeated)
    blocks = _drop_noise(_blocks(candidates, page_lines))
    running = _running_heads(pages, page_lines)
    if len(running) > len(blocks):
        current = ""
        by_page: list[list[str]] = []
        for page, lines in enumerate(page_lines):
            current = running.get(page, current)
            by_page.append([current] * len(lines))
        entries = [TocEntry(page=pages[page].page, heading=heading) for page, heading in sorted(running.items())]
        return DocumentSections(lines=by_page, content=content, entries=entries, found_by=HeadingSource.RUNNING_HEADS)
    starts = {(block.page, block.line): block.text for block in blocks}

    current = ""
    sections: list[list[str]] = []
    for page, lines in enumerate(page_lines):
        page_sections: list[str] = []
        for number in range(len(lines)):
            current = starts.get((page, number), current)
            page_sections.append(current)
        sections.append(page_sections)
    entries = [TocEntry(page=pages[block.page].page, heading=block.text) for block in blocks]
    found_by = HeadingSource.STYLE if styled else HeadingSource.NUMBERING
    return DocumentSections(lines=sections, content=content, entries=entries, found_by=found_by)
