"""Числа проверки словами механика.

Механику не нужны «оценка отклонения 0,78» и «уверенность модели 0,73»: агент
получает готовые слова и говорит ими. Пороги — наше решение: заказчик пороги
не задаёт (ответ организатора, вопрос 15 сводки). Отклонение у заглушки ML
начинается с оценки 0,5.
"""

from mechanic.domain import CheckResult, CheckStatus, SignalQuality

# Оценка отклонения: от неё — «сильное», ниже — «заметное».
STRONG_DEVIATION = 0.75
# Изменение оценки отклонения меньше этого считается «без изменений» (как на графике интерфейса).
STABLE_DELTA = 0.05
# Уверенность диагностики: от неё — «высокая», от второго порога — «средняя», ниже — «низкая».
SURE = 0.8
FAIRLY_SURE = 0.6
# Ниже этой уверенности заявки по проверке нет, нужна повторная проверка. Порог наш,
# заказчик его принял (чат задачи, 26.11.2026); интерфейс показывает его механику.
TICKET_MIN_CONFIDENCE = 0.5
LOW_CONFIDENCE_REASON = "уверенность диагностики ниже 50%: заявки по этой проверке нет, нужна повторная проверка"


# Типы неисправностей, возможные только у двигателя на одном топливе. Если тип не
# подходит двигателю машины, это ошибка модели, а не диагноз (ответ заказчика 26.11.2026).
FUEL_ONLY_FAULTS = {"F08": "дизель", "F12": "бензин", "F13": "бензин"}
MISMATCH_REASON = (
    "тип неисправности не подходит двигателю этой машины: это ошибка диагностики, "
    "нужна повторная проверка или дефектовка"
)


def fault_mismatch(check: CheckResult, fuel: str) -> bool:
    """Тип неисправности из диагностики невозможен для двигателя на этом топливе."""
    needed = FUEL_ONLY_FAULTS.get(check.anomaly_type or "")
    return needed is not None and needed != fuel


def ticket_refusal(check: CheckResult, fuel: str) -> str | None:
    """Почему по проверке нельзя оформить заявку; None — можно."""
    if check.status is not CheckStatus.ANOMALY or check.anomaly_type is None:
        return "заявка оформляется только когда проверка выявила отклонение"
    if fault_mismatch(check, fuel):
        return MISMATCH_REASON
    if check.confidence is not None and check.confidence < TICKET_MIN_CONFIDENCE:
        return LOW_CONFIDENCE_REASON
    return None


def deviation_words(check: CheckResult) -> str | None:
    """Насколько выражено отклонение; None — отклонения нет или оценки нет."""
    if check.status is not CheckStatus.ANOMALY or check.anomaly_score is None:
        return None
    return "сильное" if check.anomaly_score >= STRONG_DEVIATION else "заметное"


def certainty_words(check: CheckResult) -> str | None:
    """Уверенность акустической диагностики в результате; None — оценки нет (сбой проверки)."""
    if check.confidence is None:
        return None
    if check.confidence >= SURE:
        return "высокая уверенность"
    if check.confidence >= FAIRLY_SURE:
        return "средняя уверенность"
    if check.confidence >= TICKET_MIN_CONFIDENCE:
        return "низкая уверенность, результат стоит перепроверить"
    return "уверенность ниже 50%, нужна повторная проверка"


RECORDING_WORDS = {
    SignalQuality.GOOD: "запись чистая",
    SignalQuality.WARNING: "запись с помехами, результат менее надёжен",
    SignalQuality.BAD: "запись непригодна, выводов о двигателе нет",
}


def check_for_mechanic(check: CheckResult, fuel: str) -> dict[str, object]:
    """Результат проверки для модели: статус и тип плюс слова вместо чисел."""
    view: dict[str, object] = {
        "session_id": check.session_id,
        "status": check.status.value,
        "anomaly_type": check.anomaly_type,
        "anomaly_title": check.anomaly_title,
        "description": check.description,
        "recording": RECORDING_WORDS[check.signal_quality],
    }
    deviation = deviation_words(check)
    if deviation is not None:
        view["deviation"] = deviation
    certainty = certainty_words(check)
    if certainty is not None:
        view["certainty"] = certainty
    if check.status is CheckStatus.ANOMALY:
        if fault_mismatch(check, fuel):
            view["fits_engine"] = f"нет: {MISMATCH_REASON}; диагноз по этому типу не ставь"
        refusal = ticket_refusal(check, fuel)
        view["ticket"] = "можно оформить по просьбе механика" if refusal is None else f"нельзя: {refusal}"
    return view


def trend_words(scores: list[float]) -> str | None:
    """Динамика отклонения по оценкам от ранней проверки к поздней; None — сравнивать не с чем."""
    if len(scores) < 2:
        return None
    first, last = scores[0], scores[-1]
    if last - first > STABLE_DELTA:
        return "отклонение растёт"
    if first - last > STABLE_DELTA:
        return "отклонение снижается"
    return "без заметных изменений"
