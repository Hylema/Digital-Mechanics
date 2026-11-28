"""Системный промпт агента.

Промпт состоит из неизменной части (SYSTEM.md: личность, контекст, правила,
инструменты, формат ответа, примеры), данных сессии и оглавления руководств на
двигатель машины в конце. Неизменная часть одинакова для всех чатов и стоит в начале —
так она попадает в кэш промпта; данные чата и оглавление в течение чата не меняются и
кэшируются после первого хода.

Оглавление — заголовки руководств со страницами PDF (`mechanic.manuals.headings`): по нему
агент видит, какие разделы есть, и может открыть страницу сам, если поиск не нашёл ответа.
"""

from datetime import date
from pathlib import Path

from mechanic.domain import FleetSession, ManualContents, Vehicle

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

_CONTENTS_TEMPLATE = """
<оглавление_руководств>
Руководства на двигатель {engine}: заголовки и страницы PDF.
{documents}
</оглавление_руководств>
"""


def contents_block(engine: str, contents: list[ManualContents]) -> str:
    """Оглавления руководств на двигатель: документ, под ним «стр. N — заголовок»."""
    documents = [
        "\n" + document.document + "\n" + "\n".join(f"стр. {entry.page} — {entry.heading}" for entry in document.entries)
        for document in contents
    ]
    return _CONTENTS_TEMPLATE.format(engine=engine, documents="\n".join(documents))


def build_system_prompt(vehicle: Vehicle, session: FleetSession, today: date, contents: list[ManualContents]) -> str:
    """Системный промпт чата: неизменная часть, данные сессии и оглавление руководств на двигатель машины."""
    session_data = _SESSION_TEMPLATE.format(
        today=today.strftime("%d.%m.%Y"), plate=vehicle.vehicle_id, garage_no=vehicle.garage_no,
        model=vehicle.title(), vehicle_type=vehicle.vehicle_type, engine=vehicle.engine_model, fuel=vehicle.fuel,
        session_id=session.session_id, checked_at=session.checked_at.strftime("%d.%m.%Y %H:%M"),
    )
    return _STATIC_PROMPT + session_data + contents_block(vehicle.engine_model, contents)
