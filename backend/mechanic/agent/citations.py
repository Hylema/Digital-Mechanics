"""Ссылки на источники в тексте ответа агента и сноски по ним.

Агент ссылается так: [название документа, стр. N]. Здесь эти ссылки достаются из
текста и сверяются со страницами, которые агент реально видел в чате. Интерфейсу
уходят только подтверждённые.

Каждая подтверждённая ссылка становится сноской: на странице ищется место, на
которое опирается фраза перед ссылкой (`mechanic.manuals.passages`), и механик видит
его выделенным, а не страницу целиком. Одно и то же место, на которое ссылаются
дважды (выделенные строки той же страницы пересекаются), — одна сноска. Модель для
этого не вызывается.
"""

import re
from collections.abc import Callable

from mechanic.domain import Citation, CitationMarker, ManualFragment, SourceRef
from mechanic.manuals.passages import find_passage

# Квадратные скобки, внутри которых есть «стр.» и номера страниц.
_CITATION = re.compile(r"\[([^\[\]]*?)стр\.\s*([^\[\]]*)\]", re.IGNORECASE)
# Номера страниц сразу после «стр.»: «28», «28, 142», «5–6». Числа из названия документа дальше не берутся.
_PAGES = re.compile(r"^\s*(\d+(?:\s*[,–-]\s*\d+)*)")
_PAGE = re.compile(r"\d+")
# Ссылка «там же» — на последний названный документ.
_SAME = re.compile(r"^там\s+же\b", re.IGNORECASE)
# Фраза короче — ссылка, видимо, стоит в начале пункта: берём и предыдущую строку.
CLAIM_MIN_CHARS = 15
CLAIM_MAX_CHARS = 400

# Страница целиком по названию документа и номеру; None — такой страницы нет.
PageReader = Callable[[str, int], ManualFragment | None]


def _match_document(name: str, known: list[str]) -> str | None:
    """Название из текста → известный документ: точное совпадение или однозначное вхождение."""
    if name in known:
        return name
    lowered = name.lower()
    candidates = [doc for doc in known if lowered in doc.lower() or doc.lower() in lowered]
    return candidates[0] if len(candidates) == 1 else None


def _claim(text: str, start: int, end: int) -> str:
    """Фраза перед ссылкой: от предыдущей ссылки или начала строки до самой ссылки."""
    line_start = text.rfind("\n", 0, end) + 1
    claim = text[max(start, line_start):end].strip()
    if len(claim) < CLAIM_MIN_CHARS:
        previous_line = text.rfind("\n", 0, max(line_start - 1, 0)) + 1
        claim = text[max(start, previous_line):end].strip()
    return claim[-CLAIM_MAX_CHARS:]


def _highlighted(citation: Citation) -> set[int]:
    """Номера выделенных строк на странице; без выделения — пусто."""
    return {citation.first_line + index for index in citation.highlight}


def _same_place(first: Citation, second: Citation) -> bool:
    """Одно место: та же страница и выделенные строки пересекаются (или выделения нет у обеих)."""
    if (first.document, first.page) != (second.document, second.page):
        return False
    one, other = _highlighted(first), _highlighted(second)
    return bool(one & other) if one or other else True


def cite(
    text: str, seen: set[tuple[str, int]], read_page: PageReader,
) -> tuple[list[SourceRef], list[Citation], list[CitationMarker]]:
    """Подтверждённые источники ответа, сноски по ним и ссылки в тексте с номерами сносок.

    Короткая ссылка без названия ([стр. 3, 5]) и «там же» относятся к последнему
    названному документу, а если документ в чате один — к нему.
    """
    known = sorted({document for document, _page in seen})
    current = known[0] if len(known) == 1 else None
    sources: list[SourceRef] = []
    citations: list[Citation] = []
    markers: list[CitationMarker] = []
    previous_end = 0
    for match in _CITATION.finditer(text):
        claim = _claim(text, previous_end, match.start())
        previous_end = match.end()
        name = match.group(1).strip().rstrip(",;:").strip()
        if name and not _SAME.match(name):
            current = _match_document(name, known)
        pages = _PAGES.match(match.group(2))
        if current is None or pages is None:
            continue
        numbers: list[int] = []
        for page_text in _PAGE.findall(pages.group(1)):
            source = SourceRef(document=current, page=int(page_text))
            if source.key() not in seen:
                continue
            if source not in sources:
                sources.append(source)
            page = read_page(current, source.page)
            if page is None:
                continue
            passage = find_passage(claim, page.text)
            candidate = Citation(
                number=len(citations) + 1, document=current, page=source.page, lines=passage.lines,
                first_line=passage.first_line, highlight=passage.highlight, ocr=page.ocr,
            )
            same = next((citation for citation in citations if _same_place(citation, candidate)), None)
            if same is None:
                citations.append(candidate)
                same = candidate
            if same.number not in numbers:
                numbers.append(same.number)
        if numbers:
            markers.append(CitationMarker(text=match.group(0), numbers=numbers))
    return sources, citations, markers
