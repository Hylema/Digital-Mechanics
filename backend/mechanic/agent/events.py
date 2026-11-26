"""События хода агента, которые сервис отдаёт клиенту потоком, и лента чата из них.

Лента чата (`ChatEvent`) хранится в базе и отдаётся интерфейсу при открытии чата:
это события ходов в том же виде, что шли потоком, плюс сообщения механика и
отправка заявки. Размышления модели и маркер конца хода в ленту не попадают.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

from mechanic.domain import Citation, CitationMarker, SourceRef


class TokenEvent(BaseModel):
    """Текст ответа агента: готовое сообщение целиком."""

    type: Literal["token"] = "token"
    text: str


class ThinkingEvent(BaseModel):
    """Размышление модели перед ответом или вызовом инструмента."""

    type: Literal["thinking"] = "thinking"
    text: str


class ToolStartEvent(BaseModel):
    """Агент вызвал инструмент."""

    type: Literal["tool_start"] = "tool_start"
    call_id: str
    name: str
    input: dict[str, object]


class ToolEndEvent(BaseModel):
    """Инструмент вернул результат."""

    type: Literal["tool_end"] = "tool_end"
    call_id: str
    result: str
    is_error: bool


class SourcesEvent(BaseModel):
    """Источники последнего ответа: ссылки из текста, подтверждённые выдачей поиска.

    citations — сноски: место на странице, на которое опирается фраза рядом со ссылкой;
    markers — как ссылки написаны в ответе и какие у них сноски: по ним интерфейс заменяет
    «[Руководство, стр. 28]» на «[1]». В ленте, записанной до сносок, их нет.
    """

    type: Literal["sources"] = "sources"
    sources: list[SourceRef]
    citations: list[Citation] = Field(default_factory=list)
    markers: list[CitationMarker] = Field(default_factory=list)


class DoneEvent(BaseModel):
    """Ход завершён успешно."""

    type: Literal["done"] = "done"


class ErrorEvent(BaseModel):
    """Ход завершился ошибкой."""

    type: Literal["error"] = "error"
    message: str


AgentEvent = (
    TokenEvent | ThinkingEvent | ToolStartEvent | ToolEndEvent | SourcesEvent | DoneEvent | ErrorEvent
)


class UserEvent(BaseModel):
    """Сообщение механика в ленте чата."""

    type: Literal["user"] = "user"
    content: str
    # Сколько фото механик приложил к сообщению: сами фото в ленте не хранятся.
    images: int = 0


class TicketSentEvent(BaseModel):
    """Механик подтвердил заявку, ТОиР выдал номер."""

    type: Literal["ticket_sent"] = "ticket_sent"
    ticket_number: str


ChatEvent = Annotated[
    UserEvent | TokenEvent | ToolStartEvent | ToolEndEvent | SourcesEvent | ErrorEvent | TicketSentEvent,
    Field(discriminator="type"),
]
CHAT_EVENT: TypeAdapter[ChatEvent] = TypeAdapter(ChatEvent)
# События хода, которые попадают в ленту чата.
FEED_EVENT_TYPES = (TokenEvent, ToolStartEvent, ToolEndEvent, SourcesEvent, ErrorEvent)
