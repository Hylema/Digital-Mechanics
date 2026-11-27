"""Реестр чатов на PostgreSQL и миграции."""

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.util import CommandError
from sqlalchemy import make_url

from mechanic.agent.events import TicketSentEvent, TokenEvent, ToolStartEvent, UserEvent
from mechanic.domain import CheckResult, ManualFragment, TicketDraft, TicketReference, TicketUrgency
from mechanic.storage.chats import ChatRegistry, TurnStats, UnknownChatError, UnknownSessionError
from mechanic.storage.db import Database
from mechanic.storage.migrate import alembic_config


def make_session(session_id: str, day: int, status: str) -> dict[str, object]:
    anomaly = status == "anomaly"
    failed = status == "check_failed"
    return {
        "session_id": session_id, "checked_at": f"2026-11-{day:02d}T10:00:00+03:00", "vehicle_id": "P456AT178",
        "status": status, "anomaly_type": "F04" if anomaly else None,
        "anomaly_title": "Ремённый привод агрегатов" if anomaly else None,
        "anomaly_score": None if failed else 0.6, "confidence": None if failed else 0.8,
        "signal_quality": "bad" if failed else "good", "description": "Свист.", "model_version": "mock-v1",
    }


VEHICLE = {
    "vehicle_id": "P456AT178", "garage_no": "Г-101", "make": "МАЗ", "model": "МАЗ-5337",
    "vehicle_type": "грузовой автомобиль", "engine_model": "ЯМЗ-236М2", "fuel": "дизель",
    "sessions": [make_session("S-0001", 10, "normal"), make_session("S-0002", 20, "anomaly"),
                 make_session("S-0003", 25, "check_failed")],
}
FLEET = {"schema_version": 1, "vehicles": [VEHICLE]}
FAULT_TYPES = [{"code": "F04", "title": "Ремённый привод агрегатов"}]
CHECK = CheckResult.model_validate({key: value for key, value in VEHICLE["sessions"][1].items() if key != "checked_at"})


@pytest.fixture
def fleet_files(tmp_path: Path) -> tuple[Path, Path]:
    vehicles = tmp_path / "vehicles.json"
    vehicles.write_text(json.dumps(FLEET, ensure_ascii=False), encoding="utf-8")
    faults = tmp_path / "fault_types.json"
    faults.write_text(json.dumps(FAULT_TYPES, ensure_ascii=False), encoding="utf-8")
    return vehicles, faults


def make_registry(files: tuple[Path, Path], url: str) -> ChatRegistry:
    return ChatRegistry(files[0], files[1], Database(url, pooled=False))


def test_fleet_file_is_read(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    registry = make_registry(fleet_files, clean_database_url)
    vehicle = registry.vehicle("P456AT178")
    assert vehicle.engine_model == "ЯМЗ-236М2" and len(vehicle.sessions) == 3
    assert registry.fault_types()[0].title == "Ремённый привод агрегатов"


def test_chat_state_survives_restart(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        chat = await registry.create("P456AT178", "S-0002")
        assert chat.check is None
        chat.check = CHECK
        chat.turns = 2
        chat.remember([ManualFragment(document="Руководство", page=12, text="…")])
        chat.draft = TicketDraft(
            vehicle_id="P456AT178", session_id="S-0002", anomaly_type="F04", conclusion="Свист ремня",
            urgency=TicketUrgency.MEDIUM, urgency_reason="Растёт", operations=["Проверить натяжение"],
            spare_parts=[], references=[TicketReference(manual="Руководство", pdf_page=12)],
        )
        chat.draft_confirmed = True
        chat.ticket_number = "TKT-0001"
        await registry.save(chat)
        # Повторное сохранение не дублирует страницы.
        await registry.save(chat)

        # Новый реестр — как после перезапуска сервиса: чат читается из базы.
        restored = await make_registry(fleet_files, clean_database_url).get(chat.chat_id)
        assert restored is not chat
        assert restored.turns == 2 and restored.ticket_number == "TKT-0001" and restored.draft_confirmed
        assert restored.seen_sources == {("Руководство", 12)}
        assert restored.draft == chat.draft
        assert restored.check == CHECK and restored.session_id == "S-0002"
        assert restored.created_at == chat.created_at

    asyncio.run(scenario())


def test_chat_takes_latest_session_by_default(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        assert (await registry.create("P456AT178", None)).session_id == "S-0003"
        with pytest.raises(UnknownSessionError):
            await registry.create("P456AT178", "S-9999")

    asyncio.run(scenario())


def test_history_ends_with_chat_session(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    """Проверки после проверки чата к разбору не относятся."""

    async def scenario() -> list[str]:
        chat = await make_registry(fleet_files, clean_database_url).create("P456AT178", "S-0002")
        return [item.session_id for item in chat.history()]

    assert asyncio.run(scenario()) == ["S-0001", "S-0002"]


def test_draft_serializes_to_customer_contract() -> None:
    draft = TicketDraft(
        vehicle_id="P456AT178", session_id="S-0002", anomaly_type="F04", conclusion="Свист ремня",
        urgency=TicketUrgency.LOW, urgency_reason="Впервые", operations=["Проверить натяжение"],
        spare_parts=[], references=[TicketReference(manual="236-3902150-Б РЭ", pdf_page=40)],
    )
    assert draft.toir_payload() == {
        "vehicle_id": "P456AT178", "session_id": "S-0002", "anomaly_type": "F04", "conclusion": "Свист ремня",
        "urgency": "low", "operations": ["Проверить натяжение"], "spare_parts": [],
        "references": [{"manual": "236-3902150-Б РЭ", "pdf_page": 40}],
    }


def test_same_chat_is_one_object(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> None:
        chat_id = (await make_registry(fleet_files, clean_database_url).create("P456AT178", None)).chat_id
        registry = make_registry(fleet_files, clean_database_url)
        first, second = await asyncio.gather(registry.get(chat_id), registry.get(chat_id))
        assert first is second

    asyncio.run(scenario())


def test_unknown_chat(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    with pytest.raises(UnknownChatError):
        asyncio.run(make_registry(fleet_files, clean_database_url).get("нет-такого"))


def test_usage_summary(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> dict[str, int]:
        registry = make_registry(fleet_files, clean_database_url)
        assert (await registry.usage_summary())["turns"] == 0
        chat = await registry.create("P456AT178", None)
        now = datetime.now(timezone.utc)
        await registry.record_turn(chat.chat_id, TurnStats(
            started_at=now, duration_ms=1000, outcome="completed", model_calls=2, tool_calls=1, input_tokens=100,
            cache_read_tokens=50, output_tokens=30,
        ))
        await registry.record_turn(chat.chat_id, TurnStats(started_at=now, duration_ms=500, outcome="timeout"))
        return await registry.usage_summary()

    assert asyncio.run(scenario()) == {
        "turns": 2, "chats": 1, "duration_ms": 1500, "model_calls": 2, "tool_calls": 1, "tool_errors": 0,
        "input_tokens": 100, "cache_read_tokens": 50, "output_tokens": 30, "failed_turns": 1,
    }


def test_models_match_migrations(database_url: str) -> None:
    """Таблицы в коде и миграции не расходятся: иначе нужна новая миграция."""
    try:
        command.check(alembic_config(database_url))
    except CommandError as error:
        pytest.fail(f"Модели изменены без миграции: {error}")


def test_feed_and_vehicle_chats(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        older = await registry.create("P456AT178", "S-0001")
        newer = await registry.create("P456AT178", "S-0002")
        feed = [
            ToolStartEvent(call_id="c1", name="get_diagnosis", input={}),
            TokenEvent(text="Ответ"),
            UserEvent(content="А момент затяжки?"),
            TicketSentEvent(ticket_number="TKT-0001"),
        ]
        for event in feed:
            await registry.add_event(newer.chat_id, event)
        newer.check = CHECK
        newer.ticket_number = "TKT-0001"
        await registry.save(newer)

        restarted = make_registry(fleet_files, clean_database_url)
        assert await restarted.events(newer.chat_id) == feed
        assert await restarted.events(older.chat_id) == []
        chats = await restarted.vehicle_chats("P456AT178")
        assert [chat.chat_id for chat in chats] == [newer.chat_id, older.chat_id]
        assert chats[0].check == CHECK and chats[0].ticket_number == "TKT-0001"
        assert chats[1].check is None and chats[1].session.session_id == "S-0001"

    asyncio.run(scenario())


def test_closed_chat_is_hidden_but_usage_stays(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        chat = await registry.create("P456AT178", None)
        await registry.record_turn(chat.chat_id, TurnStats(started_at=datetime.now(timezone.utc), outcome="completed"))
        await registry.close(chat.chat_id)
        restarted = make_registry(fleet_files, clean_database_url)
        with pytest.raises(UnknownChatError):
            await restarted.get(chat.chat_id)
        assert await restarted.vehicle_chats("P456AT178") == []
        assert (await restarted.usage_summary())["turns"] == 1

    asyncio.run(scenario())


def test_prototype_chat_without_session_is_not_opened(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    """Чаты прототипа без session_id остаются ради расхода, но не открываются и не показываются."""

    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        chat = await registry.create("P456AT178", None)
        plain = make_url(clean_database_url).set(drivername="postgresql").render_as_string(hide_password=False)
        with psycopg.connect(plain, autocommit=True) as connection:
            connection.execute("UPDATE chats SET session_id = NULL")
        restarted = make_registry(fleet_files, clean_database_url)
        with pytest.raises(UnknownChatError):
            await restarted.get(chat.chat_id)
        assert await restarted.vehicle_chats("P456AT178") == []

    asyncio.run(scenario())


def test_vehicle_tickets_and_one_ticket_per_check(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    """Заявки машины видны и после удаления чата (память B1); черновик удалённого чата — нет."""

    def draft(session_id: str) -> TicketDraft:
        return TicketDraft(
            vehicle_id="P456AT178", session_id=session_id, anomaly_type="F04", conclusion="Свист ремня",
            urgency=TicketUrgency.HIGH, urgency_reason="Растёт", operations=["Проверить натяжение"],
            spare_parts=[], references=[TicketReference(manual="Руководство", pdf_page=12)],
        )

    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        sent = await registry.create("P456AT178", "S-0002")
        sent.draft, sent.ticket_number = draft("S-0002"), "TKT-0001"
        await registry.save(sent)
        await registry.close(sent.chat_id)
        drafted = await registry.create("P456AT178", "S-0001")
        drafted.draft = draft("S-0001")
        await registry.save(drafted)
        forgotten = await registry.create("P456AT178", "S-0003")
        forgotten.draft = draft("S-0003")
        await registry.save(forgotten)
        await registry.close(forgotten.chat_id)

        tickets = {ticket.session.session_id: ticket for ticket in await registry.vehicle_tickets("P456AT178")}
        assert set(tickets) == {"S-0001", "S-0002"}
        assert tickets["S-0002"].ticket_number == "TKT-0001" and not tickets["S-0002"].chat_open
        assert tickets["S-0001"].ticket_number is None and tickets["S-0001"].chat_open
        assert await registry.session_ticket("P456AT178", "S-0002") == "TKT-0001"
        assert await registry.session_ticket("P456AT178", "S-0001") is None

    asyncio.run(scenario())


def test_report_is_saved_with_chat_and_check(fleet_files: tuple[Path, Path], clean_database_url: str) -> None:
    async def scenario() -> None:
        registry = make_registry(fleet_files, clean_database_url)
        chat = await registry.create("P456AT178", "S-0002")
        first = await registry.add_report(chat, "no_answer", "Нет момента затяжки")
        second = await registry.add_report(chat, "error", "")
        reports = await registry.reports()
        assert [row.id for row in reports] == [second, first]
        assert reports[1].vehicle_id == "P456AT178" and reports[1].session_id == "S-0002"
        assert reports[1].kind == "no_answer" and reports[1].comment == "Нет момента затяжки"

    asyncio.run(scenario())
