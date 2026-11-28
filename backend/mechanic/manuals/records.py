"""Записи поискового индекса: что из разобранного руководства попадает в поиск и в каком виде.

Записи трёх видов:

- **фрагмент** — кусок страницы до CHUNK_CHARS знаков с перекрытием, чтобы норматив не
  отрывался от фразы, к которой относится. Это то, что видят судья и агент;
- **строка норматива** — одна строка фрагмента со значением: число с единицей, допуск или
  диапазон («для впускных клапанов: 0,30-0,40 мм»). Вектор фрагмента — смесь двадцати строк
  таблицы, и вопрос об одном моменте затяжки с ним связан слабо; строка же совпадает с ним
  почти дословно. Найденная строка ведёт к своему фрагменту: судья и агент получают фрагмент
  целиком и пометку, какая строка в нём совпала;
- **рисунок** — подпись с расшифровкой позиций, строки текста, которые на рисунок ссылаются
  («см. рис. 12»), и описание изображения, если оно составлено (`mechanic.manuals.figures`).
  Так рисунок находится словами, которыми о нём спросит механик («порядок затяжки», «шкив»),
  даже если их нет в подписи.

Над текстом каждой записи в индексе стоят раздел (ближайший заголовок) и подпись таблицы,
внутри которой запись, — в том числе на странице продолжения таблицы, где подписи нет. Это
и есть «привязка» фрагмента: продолжение таблицы неисправностей без названия неисправности
иначе не связывается с вопросом. Судье и агенту раздел и таблица уходят отдельными полями.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from mechanic.domain import FigureRef
from mechanic.manuals.headings import DocumentSections
from mechanic.manuals.parsing import ParsedDocument, ParsedPage, referenced_figures

# Фрагмент — кусок страницы такого размера с перекрытием.
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 200
# Меняется при изменении записей индекса: нарезки, строк нормативов, рисунков, привязок.
CHUNKING_VERSION = 2
# Сколько рисунков прикладывается к одному фрагменту.
FRAGMENT_FIGURES_LIMIT = 5
# Сколько строк, ссылающихся на рисунок, попадает в его запись, и сколько знаков от каждой.
FIGURE_REFERENCES_LIMIT = 3
FIGURE_REFERENCE_CHARS = 300
# Строка норматива без букв («(7,0-8,0)», «+0,015») получает подпись из предыдущих строк: до стольких знаков.
ROW_LABEL_CHARS = 120
HEADER_SEPARATOR = " · "

_LETTER = re.compile(r"[^\W\d_]")
# Единицы измерения нормативов руководств. Регистр важен: «В» — вольт, «в» — предлог.
_UNIT = (
    r"(?:мм|см|мкм|Н\s?[·•.∙]?\s?м|кгс\s?[·•.∙]?\s?м|кгс/см2|кгс/см²|кгс/см|кПа|МПа|бар|°\s?[CС]|°|"
    r"л|мл|об/мин|мин-1|мин|ч|км|кг|%|кВт|л\.с\.)"
)
# Число с единицей: «0,30 мм», «73,54 Н•м», «95 °С».
_NUMBER_WITH_UNIT = re.compile(rf"\d(?:[\d\s]*\d)?(?:[.,]\d+)?\s?{_UNIT}(?![а-яёa-z])")
# Допуск: «± 4,9», «+0,015», «-0,3».
_TOLERANCE = re.compile(r"±\s?\d|(?<![\w\d])[+\-−–]\s?\d+[.,]\d+")
# Диапазон десятичных чисел или через многоточие: «0,30-0,40», «245…275», «7,0-8,0».
_DECIMAL_RANGE = re.compile(r"\d+[.,]\d+\s?[-–−]\s?\d+[.,]\d+|\d+(?:[.,]\d+)?\s?(?:…|\.\.\.)\s?\d+(?:[.,]\d+)?")
# Диапазон целых чисел: «700-800», «1-4-2-5». Обозначения деталей («236-1007176») — не диапазоны.
_INTEGER_RANGE = re.compile(r"(?<![\d.,-])(\d{1,4})\s?[-–]\s?(\d{1,4})(?![\d.,])")
# Подпись таблицы: «Таблица 3», «Таблица 2.1 - Предельно-допустимые значения», «Табл. 5».
_TABLE = re.compile(r"^(?:Таблица|Табл\.)\s*(\d+(?:\.\d+)*)\.?\s*(?:[-–—]\s*)?(.*)$")
# Продолжение таблицы на следующей странице: «Продолжение таблицы 3», «Окончание табл. 3».
_TABLE_CONTINUED = re.compile(r"^(?:Продолжение|Окончание)\s+(?:таблицы|табл\.)\s*(\d+(?:\.\d+)*)", re.IGNORECASE)


class RecordKind(StrEnum):
    """Вид записи индекса."""

    TEXT = "text"
    ROW = "row"
    FIGURE = "figure"


@dataclass(frozen=True)
class IndexRecord:
    """Запись индекса.

    start, end — строки фрагмента на странице [start, end): у строки норматива это её фрагмент,
    у рисунка — строка подписи. text — что получают судья и агент: текст фрагмента, у рисунка —
    его описание. indexed — что ищется: раздел и таблица над текстом записи. row — у строки
    норматива сама строка с подписью.
    """

    kind: RecordKind
    page: int
    start: int
    end: int
    section: str
    table: str
    text: str
    indexed: str
    row: str
    figures: list[FigureRef]
    ocr: bool

    def parent(self, document_id: str) -> str:
        """Ключ того, что найдено: фрагмент страницы (строка норматива ведёт к нему) или рисунок."""
        if self.kind == RecordKind.FIGURE:
            return f"{document_id}:{self.page}:рис.{self.figures[0].number}:{self.start}"
        return f"{document_id}:{self.page}:{self.start}:{self.end}"


def chunk_ranges(lines: list[str]) -> list[tuple[int, int]]:
    """Разрезать строки страницы на фрагменты с перекрытием: границы [начало, конец) по номерам строк."""
    if len("\n".join(lines)) <= CHUNK_CHARS:
        return [(0, len(lines))]
    ranges: list[tuple[int, int]] = []
    start = 0
    size = 0
    for number, line in enumerate(lines):
        if size + len(line) > CHUNK_CHARS and number > start:
            ranges.append((start, number))
            # Перекрытие: хвост предыдущего фрагмента переносится в следующий.
            tail = number
            tail_size = 0
            while tail > start and tail_size + len(lines[tail - 1]) <= CHUNK_OVERLAP:
                tail -= 1
                tail_size += len(lines[tail])
            start = tail
            size = tail_size
        size += len(line)
    if start < len(lines):
        ranges.append((start, len(lines)))
    return ranges


def contextual(header: list[str], text: str) -> str:
    """Текст записи для поиска: привязки строкой над текстом. Привязка, которая уже стоит в тексте, не повторяется."""
    shown = [item for item in header if item and item not in text]
    return f"{HEADER_SEPARATOR.join(shown)}\n{text}" if shown else text


def has_norm_value(line: str) -> bool:
    """В строке есть значение норматива: число с единицей, допуск или диапазон."""
    if _NUMBER_WITH_UNIT.search(line) or _TOLERANCE.search(line) or _DECIMAL_RANGE.search(line):
        return True
    return any(int(low) <= int(high) for low, high in _INTEGER_RANGE.findall(line))


def _letters(text: str) -> int:
    return len(_LETTER.findall(text))


def _row_label(lines: list[str], number: int) -> str:
    """Строка норматива с подписью: строка без букв («(7,0-8,0)») получает предыдущие строки с буквами."""
    line = lines[number]
    if _letters(line) >= 3:
        return line
    label: list[str] = []
    for previous in reversed(lines[max(0, number - 3):number]):
        label.insert(0, previous)
        if _letters(" ".join(label)) >= 3 or len(" ".join(label)) >= ROW_LABEL_CHARS:
            break
    return " ".join(label + [line])[-(ROW_LABEL_CHARS + len(line)):]


class TableCaptions:
    """Подписи таблиц документа: какая таблица действует на строке страницы.

    Таблица начинается подписью «Таблица N …» (если название на следующей строке — берётся и
    оно) и продолжается до конца страницы; на следующих страницах — со строки «Продолжение
    таблицы N». Номера таблиц повторяются (в руководстве из модулей данных у каждого модуля свои),
    поэтому продолжение берёт подпись ближайшей предыдущей таблицы с этим номером.
    """

    def __init__(self, pages: list[ParsedPage]) -> None:
        # Страница → [(номер строки, подпись)] по порядку строк.
        self._marks: dict[int, list[tuple[int, str]]] = {}
        latest: dict[str, str] = {}
        for page in pages:
            lines = page.text.split("\n")
            marks: list[tuple[int, str]] = []
            for number, line in enumerate(lines):
                caption = _TABLE.match(line)
                if caption is not None:
                    title = caption.group(2).strip()
                    following = lines[number + 1] if number + 1 < len(lines) else ""
                    if not _letters(title) and _letters(following) >= 3 and not _TABLE.match(following):
                        title = following
                    text = f"Таблица {caption.group(1)}" + (f". {title}" if title else "")
                    latest[caption.group(1)] = text
                    marks.append((number, text))
                    continue
                continued = _TABLE_CONTINUED.match(line)
                if continued is not None:
                    marks.append((number, latest.get(continued.group(1), f"Таблица {continued.group(1)}")))
            if marks:
                self._marks[page.page] = marks

    def at(self, page: int, end: int) -> str:
        """Подпись таблицы, которая действует в строках страницы до end: последняя начатая до конца фрагмента."""
        started = [caption for number, caption in self._marks.get(page, []) if number < end]
        return started[-1] if started else ""


def fragment_figures(parsed: ParsedDocument, page: ParsedPage, text: str) -> list[FigureRef]:
    """Рисунки фрагмента: со своей страницы и упомянутые в его тексте («см. рис. 12»)."""
    figures = {figure.number: figure for figure in page.figures}
    for number in referenced_figures(text):
        found = parsed.figure(number, page.page)
        if found is not None:
            figures.setdefault(number, found)
    return list(figures.values())[:FRAGMENT_FIGURES_LIMIT]


def _figure_references(parsed: ParsedDocument) -> dict[tuple[int, str], list[str]]:
    """Строки текста, которые ссылаются на рисунок: (страница рисунка, номер) → строки."""
    found: dict[tuple[int, str], list[str]] = {}
    for page in parsed.pages:
        for line in page.text.split("\n"):
            for number in referenced_figures(line):
                figure = parsed.figure(number, page.page)
                if figure is None:
                    continue
                lines = found.setdefault((figure.page, figure.number), [])
                if len(lines) < FIGURE_REFERENCES_LIMIT and line not in lines:
                    lines.append(line[:FIGURE_REFERENCE_CHARS])
    return found


def figure_text(figure: FigureRef, references: list[str], description: str) -> str:
    """Запись рисунка для судьи и агента: подпись, ссылки на него в тексте и описание изображения."""
    parts = [f"Рисунок {figure.number}, стр. {figure.page}. {figure.caption}".rstrip()]
    if references:
        parts.append("В тексте: " + " | ".join(references))
    if description:
        parts.append(f"На изображении: {description}")
    return "\n".join(parts)


def document_records(
    parsed: ParsedDocument, sections: DocumentSections, descriptions: dict[tuple[int, str], str],
) -> list[IndexRecord]:
    """Записи индекса одного документа. descriptions — описания изображений: (страница, номер рисунка) → описание.

    Страницы без текста (чертёж без подписей) фрагментов не дают; описание такого изображения
    (номер рисунка пустой) становится записью рисунка без номера.
    """
    tables = TableCaptions(parsed.pages)
    references = _figure_references(parsed)
    records: list[IndexRecord] = []
    for page_index, page in enumerate(parsed.pages):
        lines = page.text.split("\n")
        if page.searchable:
            for start, end in chunk_ranges(lines):
                chunk = "\n".join(lines[start:end])
                section = sections.chunk_section(page_index, start, end)
                table = tables.at(page.page, end)
                figures = fragment_figures(parsed, page, chunk)
                records.append(IndexRecord(
                    kind=RecordKind.TEXT, page=page.page, start=start, end=end, section=section, table=table,
                    text=chunk, indexed=contextual([section, table], chunk), row="", figures=figures, ocr=page.ocr,
                ))
                for number in range(start, end):
                    if not has_norm_value(lines[number]):
                        continue
                    row = _row_label(lines, number)
                    records.append(IndexRecord(
                        kind=RecordKind.ROW, page=page.page, start=start, end=end, section=section,
                        table=tables.at(page.page, number + 1), text=chunk,
                        indexed=contextual([section, tables.at(page.page, number + 1)], row), row=row,
                        figures=figures, ocr=page.ocr,
                    ))
        for figure in page.figures:
            line = next((number for number, text in enumerate(lines) if text.startswith(("Рис", "рис"))
                         and figure.number in text), 0)
            section = sections.lines[page_index][line] if line < len(sections.lines[page_index]) else ""
            text = figure_text(figure, references.get((page.page, figure.number), []),
                               descriptions.get((page.page, figure.number), ""))
            records.append(IndexRecord(
                kind=RecordKind.FIGURE, page=page.page, start=line, end=line + 1, section=section, table="",
                text=text, indexed=contextual([section], text), row="", figures=[figure], ocr=page.ocr,
            ))
        unnumbered = descriptions.get((page.page, ""), "")
        if unnumbered:
            figure = FigureRef(number="", caption="изображение без подписи", page=page.page)
            section = sections.lines[page_index][0] if sections.lines[page_index] else ""
            text = figure_text(figure, [], unnumbered)
            records.append(IndexRecord(
                kind=RecordKind.FIGURE, page=page.page, start=0, end=1, section=section, table="",
                text=text, indexed=contextual([section], text), row="", figures=[figure], ocr=page.ocr,
            ))
    return records
