"""Судья поиска: проверка его ответа кодом и то, что получает агент. Модель не вызывается."""

import json

from mechanic.agent.tools import search_json
from mechanic.domain import ManualFragment
from mechanic.manuals.judge import JudgeInput, _JudgedItem, _JudgeReply, judge_message, quote_in_text, verified_result
from mechanic.manuals.search import Answer, Candidate, CandidateKind, SearchResult, Verdict


def candidate(page: int, text: str) -> JudgeInput:
    return JudgeInput(
        candidate=Candidate(
            document_id="doc", kind=CandidateKind.TEXT, table="Таблица 5. Моменты затяжки", start=0, end=3,
            rows=["Болты головки 235-255 Н·м"], score=0.1,
            fragment=ManualFragment(document="Руководство", page=page, section="Сборка", text=text),
        ),
        before="конец прошлой страницы", after="начало следующей",
    )


INPUTS = [
    candidate(10, "Болты крепления головки цилиндров\nзатянуть моментом 235-255 Н·м (24-26 кгс·м)."),
    candidate(11, "Гайки шатунов затянуть моментом 98 Н·м."),
    candidate(12, "Общие указания по сборке двигателя."),
]


def test_quote_is_checked_against_the_fragment_text() -> None:
    text = INPUTS[0].candidate.fragment.text
    # Регистр, пробелы, переносы строк и знаки не важны; «…» разделяет части выписки.
    assert quote_in_text("болты крепления головки цилиндров затянуть моментом 235-255 Н·м", text)
    assert quote_in_text("Болты крепления … 235-255 Н·м", text)
    # Пересказ и выдуманное число не подтверждаются.
    assert not quote_in_text("Болты головки затягивают моментом 240 Н·м", text)
    assert not quote_in_text("Н·м", text)


def test_verified_result_keeps_order_and_demotes_unconfirmed_quotes() -> None:
    reply = _JudgeReply(answer=Answer.FOUND, missing="", fragments=[
        _JudgedItem(id=2, verdict=Verdict.ANSWERS, covers="гайки шатунов", quote="выдуманная выписка"),
        _JudgedItem(id=1, verdict=Verdict.ANSWERS, covers="момент затяжки", quote="затянуть моментом 235-255 Н·м"),
        _JudgedItem(id=9, verdict=Verdict.ANSWERS, covers="нет такого", quote="—"),
    ])
    result = verified_result(reply, INPUTS)
    assert [item.candidate.fragment.page for item in result.fragments] == [10, 11]
    assert result.fragments[0].verdict == Verdict.ANSWERS and result.fragments[0].quote
    # Выписка не нашлась в тексте: фрагмент остаётся, но только «частично» и без выписки.
    assert result.fragments[1].verdict == Verdict.PARTIAL and not result.fragments[1].quote
    assert result.answer == Answer.FOUND


def test_answer_is_not_found_without_a_confirmed_answer() -> None:
    reply = _JudgeReply(answer=Answer.FOUND, missing="", fragments=[
        _JudgedItem(id=3, verdict=Verdict.ANSWERS, covers="сборка", quote="не из текста"),
    ])
    assert verified_result(reply, INPUTS).answer == Answer.PARTIAL


def test_no_answer_returns_no_fragments_even_if_some_are_named() -> None:
    reply = _JudgeReply(answer=Answer.NONE, missing="нет момента затяжки форсунок", fragments=[
        _JudgedItem(id=3, verdict=Verdict.PARTIAL, covers="сборка", quote="Общие указания по сборке двигателя."),
    ])
    result = verified_result(reply, INPUTS)
    assert result.answer == Answer.NONE and not result.fragments
    payload = json.loads(search_json(result, "ЯМЗ-536"))
    assert payload["answer"] == "нет" and "fragments" not in payload and "ЯМЗ-536" in payload["note"]


def test_judge_reads_context_table_and_matched_rows() -> None:
    message = judge_message("момент затяжки головки", ["тянуть головку", "момент затяжки болтов головки", "Болты"], INPUTS)
    for part in ["[1] Руководство, стр. 10 · текст", "Раздел: Сборка", "Таблица: Таблица 5. Моменты затяжки",
                 "Перед фрагментом: …конец прошлой страницы", "После фрагмента: начало следующей…",
                 "Совпавшие с поиском строки: Болты головки 235-255 Н·м"]:
        assert part in message


def test_agent_gets_verdicts_quotes_and_rows() -> None:
    result = SearchResult(answer=Answer.FOUND, missing="", fragments=verified_result(_JudgeReply(
        answer=Answer.FOUND, missing="", fragments=[
            _JudgedItem(id=1, verdict=Verdict.ANSWERS, covers="момент затяжки", quote="затянуть моментом 235-255 Н·м"),
        ],
    ), INPUTS).fragments)
    [fragment] = json.loads(search_json(result, "ЯМЗ-536"))["fragments"]
    assert fragment["verdict"] == "отвечает" and fragment["quote"] == "затянуть моментом 235-255 Н·м"
    assert fragment["kind"] == "текст" and fragment["page"] == 10 and fragment["table"] == "Таблица 5. Моменты затяжки"
    assert fragment["matched_rows"] == ["Болты головки 235-255 Н·м"]


def test_partial_fragment_without_quote_is_accepted() -> None:
    """У «частично» судья выписку не пишет, а при полном ответе может не писать missing: ответ всё равно разбирается."""
    reply = _JudgeReply.model_validate({"answer": "частично", "fragments": [{"id": 3, "verdict": "частично"}]})
    result = verified_result(reply, INPUTS)
    assert result.answer == Answer.PARTIAL and result.missing == ""
    assert [(item.candidate.fragment.page, item.verdict, item.quote) for item in result.fragments] == [
        (12, Verdict.PARTIAL, ""),
    ]


def test_fragments_named_off_topic_are_skipped() -> None:
    reply = _JudgeReply.model_validate({"answer": "есть", "missing": "", "fragments": [
        {"id": 2, "verdict": "не по теме", "covers": "", "quote": ""},
        {"id": 1, "verdict": "отвечает", "covers": "момент", "quote": "затянуть моментом 235-255 Н·м"},
    ]})
    result = verified_result(reply, INPUTS)
    assert [item.candidate.fragment.page for item in result.fragments] == [10]


def test_quote_from_a_two_column_page_is_confirmed_by_its_words_and_numbers() -> None:
    """На странице в две колонки pdfium перемешал строки; модель выписывает фразу в правильном порядке."""
    text = "48\n80±2ºС\n(указа\n93±2ºС. Клапан должен открываться полностью\nТемпература начала\nоткрытия основного клапана термостата должна быть"
    quote = "Температура начала открытия основного клапана термостата должна быть 80±2ºС. Конец открытия 93±2ºС"
    assert quote_in_text(quote, text)
    # Число, которого на странице нет, выписку не подтверждает, сколько бы слов ни совпало.
    assert not quote_in_text(quote.replace("80±2", "85±2"), text)
    # Латинская «C» в выписке и русская «С» в тексте — одна буква.
    assert quote_in_text("Клапан должен открываться полностью 93±2ºC", text)
