"""Текст для поиска: чистка извлечённого текста, слова для BM25, подготовка запроса.

Без индекса и моделей: только правила.
"""

import pytest

from mechanic.manuals.language import passage_vector, query_vector, words
from mechanic.manuals.parsing import ParsedPage, clean_page, clean_text, drop_noise_lines
from mechanic.manuals.queries import Speller, edit_distance, prepare, related_terms, strip_engine, thesaurus_words

# --- чистка текста из PDF ---


def test_hyphenation_mark_is_removed_inside_words_and_kept_as_hyphen_elsewhere() -> None:
    assert clean_text("при провер\x02ке вкла\x02дышей") == "при проверке вкладышей"
    assert clean_text("ЯМЗ-536, ЯМЗ\x025362") == "ЯМЗ-536, ЯМЗ-5362"


def test_symbol_font_signs_become_real_signs() -> None:
    text = "до +40 С; 4600  100 мин-1; 98 Нм; 59,75; 40; 44"
    assert clean_text(text) == "до +40 °С; 4600 ± 100 мин-1; 98 Н·м; ⌀59,75; −40; 4×4"


def test_glued_table_cells_are_separated() -> None:
    assert clean_text("Залегание колец в канавках поршней цилиндровЗаменить кольца") == (
        "Залегание колец в канавках поршней цилиндров Заменить кольца"
    )
    # Единицы с заглавной буквой внутри не трогаются.
    assert clean_text("мощность 100 кВт, давление 0,4 МПа") == "мощность 100 кВт, давление 0,4 МПа"


def test_line_end_hyphenation_is_joined() -> None:
    assert clean_text("с голов-\nкой цилиндров") == "с головкой цилиндров"


def test_ocr_noise_is_dropped_and_captions_and_tables_are_kept() -> None:
    recognized = "\n".join([
        "ken Hm М.",
        "UUU dha ae",
        "Ме — крутящий момент брутто; № — номинальная мощность брутто;",
        "Рисунок 4.10 — Фильтр тонкой очистки топлива 236-1117010-A4",
        "41,3 41,5 41,8 42,1 42,4",
        "Puc. 17. Порядок затяжки болтов, момент 90 H-m",
    ])
    assert drop_noise_lines(recognized).split("\n") == [
        "Ме — крутящий момент брутто; № — номинальная мощность брутто;",
        "Рисунок 4.10 — Фильтр тонкой очистки топлива 236-1117010-A4",
        "41,3 41,5 41,8 42,1 42,4",
        "Рис. 17. Порядок затяжки болтов, момент 90 Н·м",
    ]


def test_figures_are_found_in_cleaned_text() -> None:
    page = ParsedPage(page=5, text="Рис. 3. Схема натяже\x02ния ремня", ocr=False)
    cleaned = clean_page(page)
    assert cleaned.text == "Рис. 3. Схема натяжения ремня"
    assert [(figure.number, figure.caption) for figure in cleaned.figures] == [("3", "Схема натяжения ремня")]


def test_only_recognized_pages_lose_lines() -> None:
    """Строки текстового слоя не проверяются словарём: обозначения и таблицы остаются как есть."""
    page = ParsedPage(page=1, text="ken Hm М.\nUUU dha ae", ocr=False)
    assert clean_page(page).text == "ken Hm М.\nUUU dha ae"


# --- слова для BM25 ---


@pytest.mark.parametrize(("first", "second"), [
    ("клапан", "клапанов"),
    ("клапана", "клапаны"),
    ("Жёсткая работа", "жесткая работа"),
    ("ремённого привода", "ременный привод"),
    ("натяжение ремня", "натяжения ремней"),
    ("головки цилиндров", "головка цилиндра"),
])
def test_word_forms_are_the_same_word(first: str, second: str) -> None:
    assert words(first) == words(second)


def test_question_and_service_words_are_dropped() -> None:
    assert words("какое давление масла должно быть") == ["давление", "масло", "должный"]
    assert words("почему и сколько можно") == []


def test_decimal_numbers_stay_whole() -> None:
    assert words("зазор 0,25-0,30 мм") == ["зазор", "0_25", "0_30", "мм"]
    assert words("0.25") == words("0,25")


def test_vectors() -> None:
    assert query_vector("и в на с по").indices == []
    query = query_vector("стук клапанов, стук")
    assert len(query.indices) == 2 and set(query.values) == {1.0}
    passage = passage_vector("клапан клапана клапаны зазор", average_words=4.0)
    weights = dict(zip(passage.indices, passage.values))
    [valve] = query_vector("клапан").indices
    [gap] = query_vector("зазор").indices
    assert set(weights) == {valve, gap}
    # Слово, встретившееся трижды, весит больше, но не втрое: частота насыщается.
    assert 1 < weights[valve] / weights[gap] < 3


# --- подготовка запроса ---


@pytest.mark.parametrize(("query", "engine", "expected"), [
    ("на сколько тянуть гайки головки на 236-м?", "ЯМЗ-236М2", "на сколько тянуть гайки головки на"),
    ("объём масла в системе смазки ЯМЗ-236М2", "ЯМЗ-236М2", "объём масла в системе смазки"),
    ("какое масло лить в 536-й", "ЯМЗ-536", "какое масло лить в"),
    ("как выставить зажигание на ЗМЗ 5234 по меткам", "ЗМЗ-5234.10", "как выставить зажигание на по меткам"),
    ("гайки головы блока на 5234?", "ЗМЗ-5234.10", "гайки головы блока на"),
    ("болты головы на 409-м", "ЗМЗ-40905.10", "болты головы на"),
    # Число из руководства, обозначение детали и код ошибки не трогаются.
    ("момент 236 Н·м", "ЯМЗ-236М2", "момент 236 Н·м"),
    ("фильтр 236-1117010", "ЯМЗ-236М2", "фильтр 236-1117010"),
    ("ошибка 0562", "ЗМЗ-40905.10", "ошибка 0562"),
    # Запрос из одного названия двигателя оставляется как есть.
    ("ЯМЗ-536", "ЯМЗ-536", "ЯМЗ-536"),
])
def test_engine_is_stripped_from_query(query: str, engine: str, expected: str) -> None:
    assert strip_engine(query, engine) == expected


def test_mechanic_words_get_manual_terms() -> None:
    assert related_terms("на сколько тянуть болты головы") == ["момент затяжки", "головка цилиндров"]
    assert related_terms("помпа течёт") == ["водяной насос"]
    # «Не тянет» — про мощность, а не про затяжку.
    assert related_terms("движок не тянет в гору") == ["двигатель", "двигатель не развивает мощности"]
    # «Щуп» без масла — щуп для зазоров, а не указатель уровня масла.
    assert "указатель уровня масла" not in " ".join(related_terms("каким щупом мерить зазор клапанов"))
    assert related_terms("проверить уровень масла щупом") == ["указатель уровня масла"]


@pytest.mark.parametrize("fault", [
    "Стук коренных подшипников коленчатого вала", "Стук шатунных подшипников", "Стук поршней",
    "Стук поршневых пальцев", "Стук клапанов", "Шум привода газораспределительного механизма",
    "Износ распределительного вала и толкателей", "Детонационные стуки", "Пропуски воспламенения в цилиндре",
    "Прорыв газов через прокладку головки блока", "Шум турбокомпрессора", "Жёсткая работа дизеля",
    "Шум подшипника водяного насоса", "Шум ремённого привода навесных агрегатов",
])
def test_every_fault_type_gets_manual_terms(fault: str) -> None:
    """Названия неисправностей ML-сервиса не всегда совпадают со словами руководств."""
    assert related_terms(fault)


MANUAL_TEXT = """
Перегрев двигателя: проверить натяжение ремня привода водяного насоса и термостат.
Охлаждающая жидкость попадает в масло через прокладку головки цилиндров.
Допустимый осевой люфт вала турбокомпрессора. Давление начала впрыскивания форсунок.
Подшипники водяного насоса смазывать через пресс-масленку. Пусковой подогреватель. Пусковой.
Двигатель перегревается при пробуксовке ременного привода. Детонационные стуки.
"""


@pytest.fixture(scope="module")
def speller() -> Speller:
    return Speller([MANUAL_TEXT], thesaurus_words())


@pytest.mark.parametrize(("typo", "meant"), [
    ("антифиз", "антифриз"),            # слово из словаря синонимов
    ("перегреваеться", "перегревается"),
    ("ремёного", "ременного"),          # «ё» и пропущенная буква
    ("детонаионные", "детонационные"),  # две правки в длинном слове
    ("турбокомпресора", "турбокомпрессора"),
    ("подшибники", "подшипники"),
    ("форсунак", "форсунок"),
    ("прокдладку", "прокладку"),        # перестановка соседних букв
])
def test_typos_are_corrected_by_manual_words(speller: Speller, typo: str, meant: str) -> None:
    assert speller.correct(typo) == meant


@pytest.mark.parametrize("word", ["помпу", "движок", "масло", "тнвд", "гбц", "щуп", "термостат"])
def test_correct_and_short_words_are_left_alone(speller: Speller, word: str) -> None:
    assert speller.correct(word) is None


def test_first_letter_is_trusted(speller: Speller) -> None:
    """«впусково» — это «впускного», а не «пусковой»: в первой букве ошибаются редко."""
    assert speller.correct("впусково") is None


def test_edit_distance() -> None:
    assert edit_distance("клапан", "клапан") == 0
    assert edit_distance("антифиз", "антифриз") == 1
    assert edit_distance("прокдладка", "прокладка") == 1
    assert edit_distance("ab", "ba") == 1
    assert edit_distance("", "abc") == 3


def test_typo_correction_reaches_the_thesaurus(speller: Speller) -> None:
    prepared = prepare("антифиз попадает в масло", "ЯМЗ-536", speller)
    assert "антифриз" in prepared and "охлаждающая жидкость" in prepared


def test_prepared_query_keeps_original_words() -> None:
    prepared = prepare("помпа гудит на ЯМЗ-536", "ЯМЗ-536")
    assert prepared.startswith("помпа гудит на") and "водяной насос" in prepared and "536" not in prepared
    assert prepare("давление масла", "ЯМЗ-536") == "давление масла"


# --- ранжирование ---


def test_reranker_order_wins_when_retrieval_weight_is_small() -> None:
    from mechanic.manuals.search import fused_order

    # Отбор поставил фрагменты по порядку 0..3, реранкер считает лучшим последний.
    assert fused_order([0.1, 0.2, 0.3, 0.9], retrieval_weight=0.0) == [3, 2, 1, 0]
    assert fused_order([0.1, 0.2, 0.3, 0.9], retrieval_weight=0.5)[0] == 3


def test_retrieval_keeps_a_page_the_reranker_underrates() -> None:
    """Таблицу неисправностей отбор ставит первой, а реранкер — последней: с весом отбора она не уходит вниз."""
    from mechanic.manuals.search import fused_order

    scores = [-3.0] + [float(value) for value in range(1, 20)]
    assert fused_order(scores, retrieval_weight=0.0).index(0) == 19
    assert fused_order(scores, retrieval_weight=4.0).index(0) < 6


def test_ranking_query_keeps_engine_and_gets_terms(speller: Speller) -> None:
    from mechanic.manuals.queries import for_ranking

    ranked = for_ranking("почему греется мотор на ЯМЗ-536", "ЯМЗ-536", speller)
    assert ranked.startswith("почему греется мотор на ЯМЗ-536 (")
    assert "причины неисправности" in ranked and "перегрев двигателя" in ranked
    assert for_ranking("давление масла", "ЯМЗ-236М2", speller) == "давление масла (двигатель ЯМЗ-236М2)"
    assert for_ranking("Сколько масла заливать?", "ЯМЗ-236М2", speller).startswith(
        "Сколько масла заливать (двигатель ЯМЗ-236М2)? ("
    )
