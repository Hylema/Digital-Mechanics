"""Тела запросов и ответов API, которых нет в предметной области."""

import base64
import binascii
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from mechanic.agent.events import ChatEvent
from mechanic.domain import CheckResult, FleetSession, TicketDraft, TicketUrgency
from mechanic.languages import DEFAULT_LANGUAGE, LANGUAGES
from mechanic.storage.chats import ChatOverview


# Сколько фото в одном сообщении и какого размера (base64 около 2 МБ — JPEG около 1,5 МБ).
MAX_IMAGES = 3
MAX_IMAGE_BASE64 = 2 * 1024 * 1024


class ChatCreateRequest(BaseModel):
    vehicle_id: str
    # Проверка из истории машины, которую разобрать; null — последняя проверка.
    session_id: str | None = None


class ChatSummary(BaseModel):
    """Чат в списке чатов машины."""

    chat_id: str
    created_at: datetime
    # Проверка чата из файла парка.
    session: FleetSession
    # Ответ ML-сервиса, если агент его уже получил.
    check: CheckResult | None
    # Сколько сообщений отправлено агенту; 0 — разбор ещё не начинался.
    turns: int
    ticket_number: str | None
    # Агент сейчас отвечает в этом чате.
    running: bool
    # Вкладка свёрнута: чат виден только в списке чатов.
    minimized: bool

    @classmethod
    def of(cls, chat: ChatOverview, running: bool) -> "ChatSummary":
        return cls(
            chat_id=chat.chat_id, created_at=chat.created_at, session=chat.session, check=chat.check,
            turns=chat.turns, ticket_number=chat.ticket_number, running=running, minimized=chat.minimized,
        )


class VehicleChats(BaseModel):
    """Открытые чаты машины для значков в списке машин."""

    vehicle_id: str
    open_chats: int
    # Агент сейчас отвечает в одном из чатов машины.
    running: bool
    # Сколько заявок по машине отправлено в ТОиР из открытых чатов.
    tickets: int


class TicketSummary(BaseModel):
    """Заявка машины для блока заявок на экране машины: отправленная или черновик."""

    # None — черновик, в ТОиР не отправлен.
    ticket_number: str | None
    chat_id: str
    created_at: datetime
    session: FleetSession
    draft: TicketDraft
    chat_open: bool


class MinimizeRequest(BaseModel):
    minimized: bool


class ChatFeed(BaseModel):
    """Лента чата для интерфейса."""

    events: list[ChatEvent]
    # Агент ещё отвечает: лента будет дописываться.
    running: bool


class MessageRequest(BaseModel):
    content: str = Field(min_length=1)
    # Служебное сообщение (кнопка получения результата): агенту уходит, в ленте его нет.
    hidden: bool = False
    # Язык ответа агента: код из mechanic.languages.
    language: str = DEFAULT_LANGUAGE
    # Фото от механика: JPEG в base64 без префикса data:, интерфейс уменьшает их до отправки.
    images: list[str] = Field(default_factory=list, max_length=MAX_IMAGES)

    @field_validator("images")
    @classmethod
    def _images_fit(cls, value: list[str]) -> list[str]:
        for image in value:
            if not image:
                raise ValueError("Пустое фото")
            if len(image) > MAX_IMAGE_BASE64:
                raise ValueError("Фото слишком большое")
            try:
                base64.b64decode(image, validate=True)
            except binascii.Error as error:
                raise ValueError("Фото не в base64") from error
        return value

    @field_validator("language")
    @classmethod
    def _known_language(cls, value: str) -> str:
        if value not in LANGUAGES:
            raise ValueError(f"Неизвестный язык {value}")
        return value


class TicketState(BaseModel):
    """Состояние заявки чата: черновик, подтверждён ли он и номер, если заявка уже отправлена."""

    draft: TicketDraft | None
    confirmed: bool
    ticket_number: str | None


class TicketEdit(BaseModel):
    """Правки механика к черновику заявки перед подтверждением."""

    conclusion: str
    urgency: TicketUrgency
    operations: list[str]
    spare_parts: list[str]
    # Запись с помехами: механик подтверждает, что видел предупреждение (правило заказчика).
    warning_acknowledged: bool = False


class ManualInfo(BaseModel):
    """Руководство, доступное для просмотра."""

    id: str
    title: str
    engines: list[str]
