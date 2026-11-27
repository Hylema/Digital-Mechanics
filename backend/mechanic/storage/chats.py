"""Чаты агента: к какой машине и проверке привязан чат и что в нём накоплено.

Состояние чата хранится в PostgreSQL и переживает перезапуск сервиса. Переписка
для модели живёт в jsonl-сессии харнесса под тем же идентификатором чата, а лента
для интерфейса (сообщения механика, шаги и ответы агента, заявка) — в базе.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import TypeAdapter
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from mechanic.agent.events import CHAT_EVENT, ChatEvent
from mechanic.domain import CheckResult, FaultType, FleetSession, ManualFragment, SourceRef, TicketDraft, Vehicle
from mechanic.storage.db import Database
from mechanic.storage.models import ChatEventRow, ChatRow, ChatSourceRow, ReportRow, TurnStatRow


@dataclass(frozen=True)
class ChatOverview:
    """Чат в списке чатов машины."""

    chat_id: str
    created_at: datetime
    # Проверка чата из файла парка: по ней чат подписан ещё до ответа ML-сервиса.
    session: FleetSession
    # Ответ ML-сервиса, если агент его уже получил.
    check: CheckResult | None
    turns: int
    ticket_number: str | None
    # Вкладка свёрнута: чат есть только в списке чатов машины.
    minimized: bool = False


@dataclass(frozen=True)
class OpenChat:
    """Открытый чат: машина и идентификатор, для значков в списке машин."""

    vehicle_id: str
    chat_id: str
    has_ticket: bool


@dataclass(frozen=True)
class VehicleTicket:
    """Заявка машины: отправленная в ТОиР или черновик."""

    # None — черновик, в ТОиР не отправлен.
    ticket_number: str | None
    chat_id: str
    created_at: datetime
    # Проверка, по которой составлена заявка.
    session: FleetSession
    draft: TicketDraft
    # Чат заявки не удалён: его можно открыть.
    chat_open: bool


@dataclass
class ChatSession:
    """Один диалог механика по одной проверке одной машины.

    Машина и проверка (session_id) закрепляются при создании чата и не приходят от
    модели: диагностика, поиск по руководствам и заявка всегда относятся к ним.
    Результат проверки агент получает сам инструментом диагностики, до этого check пуст.
    """

    chat_id: str
    vehicle: Vehicle
    session_id: str
    created_at: datetime
    check: CheckResult | None
    # Сколько сообщений механика отправлено агенту: по нему видно, есть ли у чата история в харнессе.
    turns: int
    # Страницы, которые поиск реально отдавал в этом чате: только на них можно ссылаться.
    seen_sources: set[tuple[str, int]] = field(default_factory=set)
    draft: TicketDraft | None = None
    # Механик подтвердил текущий черновик: только такой агент может отправить в ТОиР.
    draft_confirmed: bool = False
    ticket_number: str | None = None

    def remember(self, fragments: list[ManualFragment]) -> None:
        self.seen_sources.update(source.key() for fragment in fragments for source in fragment.sources())

    def unknown_sources(self, sources: list[SourceRef]) -> list[SourceRef]:
        """Ссылки, которых поиск в этом чате не выдавал."""
        return [source for source in sources if source.key() not in self.seen_sources]

    def session(self) -> FleetSession:
        """Проверка чата из файла парка."""
        found = self.vehicle.session(self.session_id)
        if found is None:
            raise UnknownSessionError(f"У машины {self.vehicle.vehicle_id} нет проверки {self.session_id}")
        return found

    def history(self) -> list[FleetSession]:
        """Проверки машины до проверки чата включительно, от ранних к поздним: более поздние к разбору не относятся."""
        sessions = self.vehicle.sessions
        return sessions[: sessions.index(self.session()) + 1]

    def overview(self) -> ChatOverview:
        return ChatOverview(
            chat_id=self.chat_id, created_at=self.created_at, session=self.session(), check=self.check,
            turns=self.turns, ticket_number=self.ticket_number,
        )


@dataclass
class TurnStats:
    """Расход одного хода агента: время, вызовы, токены. Нужен для разбора сбоев и расчёта стоимости."""

    started_at: datetime
    duration_ms: int = 0
    # completed — ход завершён; error — ошибка харнесса или модели; timeout — остановлен по сроку.
    outcome: str = "error"
    model_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    # Счётчики харнесса не пересекаются: input — некэшированный ввод, cache_read — ввод из кэша.
    input_tokens: int = 0
    cache_read_tokens: int = 0
    output_tokens: int = 0


class UnknownVehicleError(Exception):
    """Машины с таким идентификатором нет в парке."""


class UnknownChatError(Exception):
    """Чата с таким идентификатором нет."""


class UnknownSessionError(Exception):
    """У машины нет проверки с таким идентификатором."""


class ChatRegistry:
    """Реестр чатов (PostgreSQL) и карточек машин (файл парка).

    Открытые чаты держит в памяти: тулы агента и ход чата работают с одним и тем
    же объектом `ChatSession`, а после каждого изменения он сохраняется в базу.
    """

    def __init__(self, vehicles_file: Path, fault_types_file: Path, database: Database) -> None:
        fleet = json.loads(vehicles_file.read_text(encoding="utf-8"))
        items = TypeAdapter(list[Vehicle]).validate_python(fleet["vehicles"])
        self._vehicles: dict[str, Vehicle] = {vehicle.vehicle_id: vehicle for vehicle in items}
        self._fault_types = TypeAdapter(list[FaultType]).validate_python(
            json.loads(fault_types_file.read_text(encoding="utf-8")),
        )
        self._chats: dict[str, ChatSession] = {}
        self._database = database

    def vehicles(self) -> list[Vehicle]:
        return list(self._vehicles.values())

    def vehicle(self, vehicle_id: str) -> Vehicle:
        vehicle = self._vehicles.get(vehicle_id)
        if vehicle is None:
            raise UnknownVehicleError(vehicle_id)
        return vehicle

    def fault_types(self) -> list[FaultType]:
        return self._fault_types

    async def create(self, vehicle_id: str, session_id: str | None) -> ChatSession:
        """Новый чат по проверке машины; без session_id — по последней проверке."""
        vehicle = self.vehicle(vehicle_id)
        if not vehicle.sessions:
            raise UnknownSessionError(f"У машины {vehicle_id} нет проверок")
        session_id = session_id or vehicle.sessions[-1].session_id
        if vehicle.session(session_id) is None:
            raise UnknownSessionError(f"У машины {vehicle_id} нет проверки {session_id}")
        chat = ChatSession(
            chat_id=str(uuid4()), vehicle=vehicle, session_id=session_id, created_at=datetime.now(timezone.utc),
            check=None, turns=0,
        )
        async with self._database.session() as session, session.begin():
            session.add(ChatRow(
                chat_id=chat.chat_id, vehicle_id=vehicle_id, session_id=session_id, created_at=chat.created_at,
                check_result=None, turns=0, draft_confirmed=False, closed=False,
            ))
        self._chats[chat.chat_id] = chat
        return chat

    async def get(self, chat_id: str) -> ChatSession:
        """Чат по идентификатору. Чаты прототипа без session_id и закрытые не открываются."""
        cached = self._chats.get(chat_id)
        if cached is not None:
            return cached
        async with self._database.session() as session:
            row = await session.get(ChatRow, chat_id)
            if row is None or row.session_id is None or row.closed:
                raise UnknownChatError(chat_id)
            sources = await session.execute(
                select(ChatSourceRow.document, ChatSourceRow.page).where(ChatSourceRow.chat_id == chat_id),
            )
            chat = ChatSession(
                chat_id=chat_id,
                vehicle=self.vehicle(row.vehicle_id),
                session_id=row.session_id,
                created_at=row.created_at,
                check=CheckResult.model_validate(row.check_result) if row.check_result is not None else None,
                turns=row.turns,
                seen_sources={(document, page) for document, page in sources},
                draft=TicketDraft.model_validate(row.draft) if row.draft is not None else None,
                draft_confirmed=row.draft_confirmed,
                ticket_number=row.ticket_number,
            )
        # Пока шёл запрос, тот же чат мог загрузить соседний вызов: объект чата должен быть один.
        return self._chats.setdefault(chat_id, chat)

    async def save(self, chat: ChatSession) -> None:
        """Записать текущее состояние чата. Вызывается после каждого изменения."""
        async with self._database.session() as session, session.begin():
            await session.execute(
                update(ChatRow).where(ChatRow.chat_id == chat.chat_id).values(
                    turns=chat.turns,
                    check_result=chat.check.model_dump(mode="json") if chat.check is not None else None,
                    draft=chat.draft.model_dump(mode="json") if chat.draft is not None else None,
                    draft_confirmed=chat.draft_confirmed,
                    ticket_number=chat.ticket_number,
                ),
            )
            if chat.seen_sources:
                await session.execute(
                    insert(ChatSourceRow).on_conflict_do_nothing(),
                    [
                        {"chat_id": chat.chat_id, "document": document, "page": page}
                        for document, page in chat.seen_sources
                    ],
                )

    async def vehicle_chats(self, vehicle_id: str) -> list[ChatOverview]:
        """Открытые чаты машины, новые первыми. Чаты прототипа без session_id не показываются."""
        vehicle = self.vehicle(vehicle_id)
        query = (
            select(ChatRow)
            .where(ChatRow.vehicle_id == vehicle_id, ChatRow.session_id.is_not(None), ChatRow.closed.is_(False))
            .order_by(ChatRow.created_at.desc())
        )
        # Минимизированные чаты тоже открыты: интерфейс показывает их в списке чатов.
        async with self._database.session() as session:
            rows = (await session.scalars(query)).all()
        overviews: list[ChatOverview] = []
        for row in rows:
            fleet_session = vehicle.session(row.session_id or "")
            if fleet_session is None:
                continue
            check = CheckResult.model_validate(row.check_result) if row.check_result is not None else None
            overviews.append(ChatOverview(
                chat_id=row.chat_id, created_at=row.created_at, session=fleet_session, check=check,
                turns=row.turns, ticket_number=row.ticket_number, minimized=row.minimized,
            ))
        return overviews

    async def session_ticket(self, vehicle_id: str, session_id: str) -> str | None:
        """Номер заявки, уже отправленной по этой проверке из любого чата, в том числе удалённого."""
        query = (
            select(ChatRow.ticket_number)
            .where(ChatRow.vehicle_id == vehicle_id, ChatRow.session_id == session_id, ChatRow.ticket_number.is_not(None))
            .limit(1)
        )
        async with self._database.session() as session:
            return await session.scalar(query)

    async def vehicle_tickets(self, vehicle_id: str) -> list[VehicleTicket]:
        """Заявки машины, новые первыми: отправленные в ТОиР и черновики открытых чатов.
        Удалённый чат отправленную заявку не прячет: она уже в ТОиР. Черновик удалённого
        чата не показывается: открыть и отправить его нельзя."""
        vehicle = self.vehicle(vehicle_id)
        query = (
            select(ChatRow)
            .where(
                ChatRow.vehicle_id == vehicle_id,
                ChatRow.draft.is_not(None),
                (ChatRow.ticket_number.is_not(None)) | (ChatRow.closed.is_(False)),
            )
            .order_by(ChatRow.created_at.desc())
        )
        async with self._database.session() as session:
            rows = (await session.scalars(query)).all()
        tickets: list[VehicleTicket] = []
        for row in rows:
            fleet_session = vehicle.session(row.session_id or "")
            if fleet_session is None or row.draft is None:
                continue
            tickets.append(VehicleTicket(
                ticket_number=row.ticket_number, chat_id=row.chat_id, created_at=row.created_at,
                session=fleet_session, draft=TicketDraft.model_validate(row.draft), chat_open=not row.closed,
            ))
        return tickets

    async def open_chats(self) -> list[OpenChat]:
        """Открытые чаты машин парка, чья проверка есть в файле парка: как в списке чатов машины."""
        query = select(ChatRow.vehicle_id, ChatRow.chat_id, ChatRow.session_id, ChatRow.ticket_number).where(
            ChatRow.session_id.is_not(None), ChatRow.closed.is_(False),
        )
        async with self._database.session() as session:
            rows = (await session.execute(query)).all()
        return [
            OpenChat(vehicle_id=vehicle_id, chat_id=chat_id, has_ticket=ticket is not None)
            for vehicle_id, chat_id, session_id, ticket in rows
            if vehicle_id in self._vehicles and self._vehicles[vehicle_id].session(session_id) is not None
        ]

    async def set_minimized(self, chat_id: str, minimized: bool) -> None:
        """Свернуть вкладку чата или вернуть её."""
        async with self._database.session() as session, session.begin():
            await session.execute(update(ChatRow).where(ChatRow.chat_id == chat_id).values(minimized=minimized))

    async def close(self, chat_id: str) -> None:
        """Удалить чат: он пропадает из интерфейса и не открывается. Строка остаётся ради расхода токенов."""
        async with self._database.session() as session, session.begin():
            await session.execute(update(ChatRow).where(ChatRow.chat_id == chat_id).values(closed=True))
        self._chats.pop(chat_id, None)

    async def add_report(self, chat: ChatSession, kind: str, comment: str) -> int:
        """Сохранить сообщение механика о проблеме в чате, вернуть его номер."""
        row = ReportRow(
            created_at=datetime.now(timezone.utc), chat_id=chat.chat_id, vehicle_id=chat.vehicle.vehicle_id,
            session_id=chat.session_id, kind=kind, comment=comment,
        )
        async with self._database.session() as session, session.begin():
            session.add(row)
            await session.flush()
            return row.id

    async def reports(self) -> list[ReportRow]:
        """Сообщения о проблемах, новые первыми."""
        async with self._database.session() as session:
            return list((await session.scalars(select(ReportRow).order_by(ReportRow.id.desc()))).all())

    async def add_event(self, chat_id: str, event: ChatEvent) -> None:
        """Дописать событие в ленту чата."""
        async with self._database.session() as session, session.begin():
            session.add(ChatEventRow(
                chat_id=chat_id, created_at=datetime.now(timezone.utc), event=event.model_dump(mode="json"),
            ))

    async def events(self, chat_id: str) -> list[ChatEvent]:
        """Лента чата по порядку."""
        query = select(ChatEventRow.event).where(ChatEventRow.chat_id == chat_id).order_by(ChatEventRow.id)
        async with self._database.session() as session:
            rows = (await session.scalars(query)).all()
        return [CHAT_EVENT.validate_python(row) for row in rows]

    async def record_turn(self, chat_id: str, stats: TurnStats) -> None:
        async with self._database.session() as session, session.begin():
            session.add(TurnStatRow(
                chat_id=chat_id, started_at=stats.started_at, duration_ms=stats.duration_ms, outcome=stats.outcome,
                model_calls=stats.model_calls, tool_calls=stats.tool_calls, tool_errors=stats.tool_errors,
                input_tokens=stats.input_tokens, cache_read_tokens=stats.cache_read_tokens,
                output_tokens=stats.output_tokens,
            ))

    async def usage_summary(self) -> dict[str, int]:
        """Сводка расхода по всем ходам: основа расчёта стоимости эксплуатации."""
        stat = TurnStatRow

        def total(column: object) -> object:
            return func.coalesce(func.sum(column), 0)

        query = select(
            func.count().label("turns"),
            func.count(func.distinct(stat.chat_id)).label("chats"),
            total(stat.duration_ms).label("duration_ms"),
            total(stat.model_calls).label("model_calls"),
            total(stat.tool_calls).label("tool_calls"),
            total(stat.tool_errors).label("tool_errors"),
            total(stat.input_tokens).label("input_tokens"),
            total(stat.cache_read_tokens).label("cache_read_tokens"),
            total(stat.output_tokens).label("output_tokens"),
            func.count().filter(stat.outcome != "completed").label("failed_turns"),
        )
        async with self._database.session() as session:
            row = (await session.execute(query)).one()
        return {key: int(value) for key, value in row._mapping.items()}
