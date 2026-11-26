"""Результат проверки словами механика: чисел модель не получает."""

from mechanic.agent.harness import _with_language
from mechanic.agent.wording import LOW_CONFIDENCE_REASON, MISMATCH_REASON, check_for_mechanic, ticket_refusal
from mechanic.domain import CheckResult


# Машина из make() — с дизелем (ЯМЗ).
FUEL = "дизель"


def view_of(check: CheckResult) -> dict[str, object]:
    return check_for_mechanic(check, FUEL)


def refusal_of(check: CheckResult) -> str | None:
    return ticket_refusal(check, FUEL)


def make(**fields: object) -> CheckResult:
    base: dict[str, object] = {
        "vehicle_id": "B418HK98", "session_id": "S-0009", "status": "anomaly", "anomaly_type": "F01",
        "anomaly_title": "Клапанный механизм", "anomaly_score": 0.9, "confidence": 0.85, "signal_quality": "good",
        "description": "Цокот", "model_version": "mock-v1",
    }
    return CheckResult.model_validate(base | fields)


def test_anomaly_in_words_without_numbers() -> None:
    view = view_of(make())
    assert view["deviation"] == "сильное" and view["certainty"] == "высокая уверенность"
    assert view["recording"] == "запись чистая"
    assert "anomaly_score" not in view and "confidence" not in view


def test_weak_signal_and_low_confidence() -> None:
    view = view_of(make(anomaly_score=0.55, confidence=0.49, signal_quality="warning"))
    assert view["deviation"] == "заметное"
    assert view["certainty"] == "уверенность ниже 50%, нужна повторная проверка"
    assert view_of(make(confidence=0.55))["certainty"].startswith("низкая уверенность")
    assert view["recording"].startswith("запись с помехами")


def test_failed_check_has_no_deviation_or_certainty() -> None:
    view = view_of(make(
        status="check_failed", anomaly_type=None, anomaly_title=None, anomaly_score=None, confidence=None,
        signal_quality="bad",
    ))
    assert "deviation" not in view and "certainty" not in view


def test_ticket_threshold_at_half_confidence() -> None:
    assert refusal_of(make(confidence=0.5)) is None
    assert refusal_of(make(confidence=0.49)) == LOW_CONFIDENCE_REASON
    assert refusal_of(make(status="normal", anomaly_type=None)) is not None
    assert view_of(make(confidence=0.49))["ticket"].startswith("нельзя")
    assert view_of(make())["ticket"].startswith("можно")
    assert "ticket" not in view_of(make(status="normal", anomaly_type=None, anomaly_title=None))


def test_language_mark_only_for_non_russian() -> None:
    assert _with_language("Вопрос", "ru") == "Вопрос"
    assert _with_language("Вопрос", "kk") == "<язык_ответа>Қазақ тілі</язык_ответа>\nВопрос"


def test_text_next_to_tool_call_goes_to_steps() -> None:
    from mechanic.agent.events import ThinkingEvent, TokenEvent
    from mechanic.agent.harness import _map_assistant_message

    with_call = {"content": [
        {"type": "text", "text": "I'll get the diagnosis result first."},
        {"type": "tool-call", "id": "1", "name": "mcp__mechanic__get_diagnosis", "arguments": "{}"},
    ]}
    assert [type(e) for e in _map_assistant_message(with_call)] == [ThinkingEvent]
    answer = {"content": [{"type": "text", "text": "**Норма**"}]}
    assert [type(e) for e in _map_assistant_message(answer)] == [TokenEvent]


def test_fault_that_does_not_fit_engine_blocks_ticket() -> None:
    """F08 «Дизельная топливоподача» у бензинового двигателя — ошибка модели, заявки нет."""
    diesel_fault = make(anomaly_type="F08", anomaly_title="Дизельная топливоподача")
    assert ticket_refusal(diesel_fault, "бензин") == MISMATCH_REASON
    assert check_for_mechanic(diesel_fault, "бензин")["fits_engine"].startswith("нет")
    assert ticket_refusal(diesel_fault, "дизель") is None
    assert "fits_engine" not in check_for_mechanic(diesel_fault, "дизель")
