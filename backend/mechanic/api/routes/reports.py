"""Сообщения механика о проблеме в чате: неверный ответ, нет ответа, зависание.

Чат целиком (вопросы, шаги агента, найденные страницы, ответы) уже хранится в базе:
по номеру чата из сообщения его можно открыть и разобрать.
"""

from datetime import datetime
from enum import StrEnum

from fastapi import APIRouter
from pydantic import BaseModel, Field

from mechanic.api.lookups import chat_or_404
from mechanic.api.services import registry

router = APIRouter()


class ReportKind(StrEnum):
    WRONG_ANSWER = "wrong_answer"
    NO_ANSWER = "no_answer"
    ERROR = "error"
    OTHER = "other"


class ReportRequest(BaseModel):
    chat_id: str
    kind: ReportKind
    comment: str = Field(default="", max_length=2000)


class ReportCreated(BaseModel):
    report_id: int


class ReportItem(BaseModel):
    report_id: int
    created_at: datetime
    chat_id: str
    vehicle_id: str
    session_id: str | None
    kind: ReportKind
    comment: str


@router.post("/reports", status_code=201, summary="Сообщить о проблеме в чате")
async def create_report(request: ReportRequest) -> ReportCreated:
    chat = await chat_or_404(request.chat_id)
    report_id = await registry.add_report(chat, request.kind.value, request.comment.strip())
    return ReportCreated(report_id=report_id)


@router.get("/reports", summary="Сообщения о проблемах, новые первыми")
async def list_reports() -> list[ReportItem]:
    return [
        ReportItem(
            report_id=row.id, created_at=row.created_at, chat_id=row.chat_id, vehicle_id=row.vehicle_id,
            session_id=row.session_id, kind=ReportKind(row.kind), comment=row.comment,
        )
        for row in await registry.reports()
    ]
