"""Русский язык для поиска по словам (BM25): слова текста → начальные формы → вес.

Поиск по словам сравнивает слова запроса и текста. Чтобы «клапанов», «клапана» и
«клапаны» считались одним словом, слова приводятся к начальной форме словарём
pymorphy3. Стеммер Snowball (по умолчанию в fastembed) делал это непоследовательно:
«клапанов» → «клапан», а «клапана» → «клапа»; «жёсткая» → «жёстка», а «жесткая» → «жестк».

Буква «ё» заменяется на «е»: в руководствах её почти не ставят («ременный»), а в
названиях неисправностей ставят («Шум ремённого привода»).

Десятичные числа склеиваются в одно слово («0,25» → «0_25»), иначе запятая делит
их на «0» и «25», и «25» совпадает с любым числом 25 в тексте.

Вектор для Qdrant: номер слова — crc32 начальной формы, вес в тексте — частота слова
с насыщением по формуле BM25, в запросе — единица. Редкость слова (IDF) Qdrant
досчитывает сам по всей коллекции (`Modifier.IDF`).
"""

import functools
import re
import zlib
from collections import Counter

import pymorphy3
from qdrant_client import models

# Меняется при любом изменении слов или весов: вектора текста и запроса должны строиться одинаково.
BM25_VERSION = 1

# Параметры BM25: насыщение частоты слова и поправка на длину фрагмента.
BM25_K = 1.2
BM25_B = 0.75

_DECIMAL = re.compile(r"(?<=\d)[,.](?=\d)")
_WORD = re.compile(r"\w+")
MAX_WORD_CHARS = 40

# Служебные слова и слова вопроса. Они ничего не говорят о предмете и совпадают со
# случайными фрагментами («почему», «сколько», «какое»). Сравниваются начальные формы.
_STOPWORD_FORMS = frozenset("""
а без более бы быть в вам вас весь во вот впрочем всегда вы где да даже для до другой его ее ей ему если
есть еще ж же за зачем здесь и из или им иногда их к как какой каков когда конечно кто куда ли лучше между
мне много может можно мой мы на над надо наконец нас не него нее ней нельзя нет ни нибудь никогда ним них
ничего но ну о об один он она они опять от перед по под после потом потому почти при про раз разве с сам
свой себя сейчас со совсем так такой там тебя тем теперь то тогда того тоже только том тот три тут ты у уж
уже хорошо хоть чего чей чем через что чтоб чтобы чуть эти этот это я
почему сколько нужно нужный делать сделать который
""".split())


@functools.cache
def _morph() -> pymorphy3.MorphAnalyzer:
    return pymorphy3.MorphAnalyzer()


@functools.cache
def stopwords() -> frozenset[str]:
    """Служебные слова в начальной форме: «может» → «мочь», «его» → «он»."""
    return frozenset(lemma(word) for word in _STOPWORD_FORMS) | _STOPWORD_FORMS


@functools.lru_cache(maxsize=200_000)
def lemma(word: str) -> str:
    """Начальная форма слова в нижнем регистре, «ё» заменена на «е». Незнакомое слово
    (обозначение, опечатка) приводится по образцу похожих слов; число остаётся числом."""
    lowered = word.lower().replace("ё", "е")
    if not lowered.isalpha():
        return lowered
    return _morph().parse(lowered)[0].normal_form.replace("ё", "е")


@functools.lru_cache(maxsize=200_000)
def is_dictionary_word(word: str) -> bool:
    """Слово есть в словаре русского языка: не обрывок и не мусор распознавания."""
    return _morph().word_is_known(word.lower())


def words(text: str) -> list[str]:
    """Слова текста в начальной форме, без служебных: то, что сравнивает BM25."""
    text = _DECIMAL.sub("_", text)
    skip = stopwords()
    found: list[str] = []
    for word in _WORD.findall(text):
        if len(word) > MAX_WORD_CHARS:
            continue
        normal = lemma(word)
        if normal not in skip:
            found.append(normal)
    return found


def _word_id(word: str) -> int:
    return zlib.crc32(word.encode("utf-8"))


def passage_vector(text: str, average_words: float) -> models.SparseVector:
    """Вектор фрагмента: вес слова растёт с частотой и насыщается, длинный фрагмент штрафуется."""
    counts = Counter(_word_id(word) for word in words(text))
    length = sum(counts.values())
    norm = BM25_K * (1 - BM25_B + BM25_B * length / average_words) if average_words else BM25_K
    indices = sorted(counts)
    return models.SparseVector(
        indices=indices, values=[counts[index] * (BM25_K + 1) / (counts[index] + norm) for index in indices],
    )


def query_vector(text: str) -> models.SparseVector:
    """Вектор запроса: каждое слово один раз с весом 1."""
    indices = sorted({_word_id(word) for word in words(text)})
    return models.SparseVector(indices=indices, values=[1.0] * len(indices))


def average_words(texts: list[str]) -> float:
    """Средняя длина фрагмента в словах: с ней BM25 сравнивает длину каждого фрагмента."""
    return sum(len(words(text)) for text in texts) / len(texts) if texts else 0.0
