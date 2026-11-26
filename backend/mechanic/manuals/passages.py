"""Место на странице руководства, на которое опирается фраза ответа: его выделяет сноска.

Агент ссылается на страницу целиком: «…моментом 240–260 Н·м [Руководство, стр. 23]».
Механику нужна не страница, а строка с этими цифрами. Место ищется без модели: из
строк страницы берётся отрезок в одну–три строки, в котором больше всего общего с
фразой перед ссылкой. Совпавшее число весит втрое больше совпавшего слова: в нормативах
решают цифры. Слова сравниваются в начальной форме, как в поиске по словам
(`mechanic.manuals.language`). Если общего почти нет, места нет: сноска покажет начало
страницы без выделения, а не случайную строку.
"""

import re
from dataclasses import dataclass

from mechanic.manuals.language import words

# Самый длинный выделяемый отрезок и сколько строк вокруг него показывать.
PASSAGE_MAX_LINES = 3
CONTEXT_LINES = 1
# Совпавшее число весит как столько совпавших слов.
NUMBER_WEIGHT = 3
# Каждая лишняя строка отрезка — штраф: из равных отрезков берётся короче.
EXTRA_LINE_PENALTY = 0.5
# Меньше этого — место не найдено.
MIN_SCORE = 2.0
# Сколько строк начала страницы показывать, если место не нашлось.
FALLBACK_LINES = 3

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass(frozen=True)
class Passage:
    """Строки страницы вокруг места и какие из них выделить."""

    lines: list[str]
    # Номер первой из lines на странице, с нуля.
    first_line: int
    # Индексы в lines. Пусто — место не найдено.
    highlight: list[int]


def numbers(text: str) -> set[str]:
    """Числа текста; десятичная точка и запятая — одно и то же."""
    return {number.replace(".", ",") for number in _NUMBER.findall(text)}


def find_passage(claim: str, page_text: str) -> Passage:
    """Место на странице, больше всего похожее на фразу claim."""
    lines = page_text.split("\n")
    claim_words = set(words(claim))
    claim_numbers = numbers(claim)
    line_words = [set(words(line)) for line in lines]
    line_numbers = [numbers(line) for line in lines]
    best_score, best_start, best_end = 0.0, 0, 0
    for start in range(len(lines)):
        for end in range(start + 1, min(start + PASSAGE_MAX_LINES, len(lines)) + 1):
            shared_words = claim_words & set().union(*line_words[start:end])
            shared_numbers = claim_numbers & set().union(*line_numbers[start:end])
            score = NUMBER_WEIGHT * len(shared_numbers) + len(shared_words) - EXTRA_LINE_PENALTY * (end - start - 1)
            if score > best_score:
                best_score, best_start, best_end = score, start, end
    if best_score < MIN_SCORE:
        return Passage(lines=lines[:FALLBACK_LINES], first_line=0, highlight=[])
    first = max(0, best_start - CONTEXT_LINES)
    last = min(len(lines), best_end + CONTEXT_LINES)
    return Passage(
        lines=lines[first:last], first_line=first, highlight=list(range(best_start - first, best_end - first)),
    )
