"""Таблицы базы чатов (SQLAlchemy).

Схему в базе меняют только миграции из `backend/migrations`: поменял модель —
добавь миграцию. Расхождение моделей и миграций ловит `alembic check`.
"""

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Identity, Index, Integer, Text, false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ChatRow(Base):
    """Чат механика по одной машине."""

    __tablename__ = "chats"

    __table_args__ = (Index("ix_chats_vehicle_id", "vehicle_id"),)

    chat_id: Mapped[str] = mapped_column(Text, primary_key=True)
    vehicle_id: Mapped[str] = mapped_column(Text)
    # Проверка машины, которую разбирает чат. NULL — чат прототипа до контракта v6: не открывается.
    session_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Ответ ML-сервиса (CheckResult), полученный агентом в этом чате; NULL — ещё не получен.
    check_result: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    # Сколько сообщений механика отправлено агенту.
    turns: Mapped[int] = mapped_column(Integer)
    # Черновик заявки (TicketDraft) или NULL.
    draft: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    # Механик подтвердил текущий черновик.
    draft_confirmed: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Номер заявки в ТОиР, если она отправлена.
    ticket_number: Mapped[str | None] = mapped_column(Text)
    # Механик удалил чат: в интерфейсе его больше нет, строка остаётся ради расхода токенов.
    closed: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Механик свернул вкладку чата: чат виден только в списке чатов машины.
    minimized: Mapped[bool] = mapped_column(Boolean, server_default=false())


class ChatSourceRow(Base):
    """Страница руководства, которую поиск выдавал в чате: только на такие можно ссылаться."""

    __tablename__ = "chat_sources"

    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.chat_id", ondelete="CASCADE"), primary_key=True)
    document: Mapped[str] = mapped_column(Text, primary_key=True)
    page: Mapped[int] = mapped_column(Integer, primary_key=True)


class ChatEventRow(Base):
    """Событие ленты чата (ChatEvent): по ним интерфейс восстанавливает переписку."""

    __tablename__ = "chat_events"
    __table_args__ = (Index("ix_chat_events_chat_id", "chat_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.chat_id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event: Mapped[dict[str, object]] = mapped_column(JSONB)


class TurnStatRow(Base):
    """Расход одного хода агента: время, вызовы, токены."""

    __tablename__ = "turn_stats"
    __table_args__ = (Index("ix_turn_stats_chat_id", "chat_id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.chat_id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int] = mapped_column(Integer)
    # completed — ход завершён; error — ошибка харнесса или модели; timeout — остановлен по сроку.
    outcome: Mapped[str] = mapped_column(Text)
    model_calls: Mapped[int] = mapped_column(Integer)
    tool_calls: Mapped[int] = mapped_column(Integer)
    tool_errors: Mapped[int] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer)
    cache_read_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)


class ReportRow(Base):
    """Сообщение механика о проблеме в чате: неверный ответ, нет ответа, зависание."""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    chat_id: Mapped[str] = mapped_column(ForeignKey("chats.chat_id", ondelete="CASCADE"))
    vehicle_id: Mapped[str] = mapped_column(Text)
    session_id: Mapped[str | None] = mapped_column(Text)
    # wrong_answer, no_answer, error, other.
    kind: Mapped[str] = mapped_column(Text)
    comment: Mapped[str] = mapped_column(Text)
