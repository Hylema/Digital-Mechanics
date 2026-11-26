"""Системный промпт агента.

Промпт состоит из неизменной части (SYSTEM.md: личность, контекст, правила,
инструменты, формат ответа, примеры) и данных сессии в конце. Неизменная часть
одинакова для всех чатов и стоит в начале — так она попадает в кэш промпта.
"""

from datetime import date
from pathlib import Path

from mechanic.domain import FleetSession, Vehicle

_STATIC_PROMPT = (Path(__file__).resolve().parent / "SYSTEM.md").read_text(encoding="utf-8").rstrip()

_SESSION_TEMPLATE = """

<данные_сессии>
Сегодня: {today}

Машина этого диалога:
- Госномер: {plate}
- Гаражный номер: {garage_no}
- Машина: {model}, {vehicle_type}
- Двигатель: {engine}, {fuel}

Проверка этого диалога: {session_id} от {checked_at}. Проверки после неё к разбору не относятся.

Весь диалог относится только к этой машине. Поиск по руководствам уже ограничен её двигателем.
</данные_сессии>
"""


def build_system_prompt(vehicle: Vehicle, session: FleetSession, today: date) -> str:
    """Системный промпт чата: неизменная часть плюс данные сессии в конце."""
    return _STATIC_PROMPT + _SESSION_TEMPLATE.format(
        today=today.strftime("%d.%m.%Y"), plate=vehicle.vehicle_id, garage_no=vehicle.garage_no,
        model=vehicle.title(), vehicle_type=vehicle.vehicle_type, engine=vehicle.engine_model, fuel=vehicle.fuel,
        session_id=session.session_id, checked_at=session.checked_at.strftime("%d.%m.%Y %H:%M"),
    )
