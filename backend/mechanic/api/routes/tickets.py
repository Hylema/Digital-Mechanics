"""Заявка на дефектовку: черновик чата и подтверждение механиком.

Отправляет заявку в ТОиР агент инструментом submit_ticket (F5, F7 ТЗ), но только
черновик, подтверждённый здесь механиком.
"""

from fastapi import APIRouter, HTTPException

from mechanic.agent.wording import ticket_refusal
from mechanic.api.lookups import chat_or_404, vehicle_or_404
from mechanic.api.schemas import TicketEdit, TicketState, TicketSummary
from mechanic.api.services import harness, registry
from mechanic.domain import SignalQuality

router = APIRouter()


@router.get("/vehicles/{vehicle_id}/tickets", summary="Заявки машины: отправленные в ТОиР и черновики, новые первыми")
async def list_vehicle_tickets(vehicle_id: str) -> list[TicketSummary]:
    tickets = await registry.vehicle_tickets(vehicle_or_404(vehicle_id).vehicle_id)
    return [TicketSummary.model_validate(ticket, from_attributes=True) for ticket in tickets]


@router.get("/chats/{chat_id}/ticket", summary="Черновик заявки чата")
async def get_ticket(chat_id: str) -> TicketState:
    chat = await chat_or_404(chat_id)
    return TicketState(draft=chat.draft, confirmed=chat.draft_confirmed, ticket_number=chat.ticket_number)


@router.post("/chats/{chat_id}/ticket/confirm", summary="Механик подтвердил черновик, возможно с правками")
async def confirm_ticket(chat_id: str, edit: TicketEdit) -> TicketState:
    """Механик правит диагноз, приоритет, работы и запчасти. Машина, проверка, код
    неисправности и ссылки на источники закреплены за черновиком агента."""
    chat = await chat_or_404(chat_id)
    if chat.draft is None:
        raise HTTPException(status_code=409, detail="Черновика заявки нет")
    if chat.ticket_number is not None:
        raise HTTPException(status_code=409, detail=f"Заявка уже отправлена: {chat.ticket_number}")
    if harness.is_running(chat.chat_id):
        raise HTTPException(status_code=409, detail="Агент ещё отвечает: подтвердите черновик после ответа")
    # Правила заказчика проверяются и здесь: черновик мог остаться от старой версии.
    refusal = None if chat.check is None else ticket_refusal(chat.check, chat.vehicle.fuel)
    if refusal is not None:
        raise HTTPException(status_code=409, detail=f"Заявку не оформляем: {refusal}")
    if chat.check is not None and chat.check.signal_quality is SignalQuality.WARNING and not edit.warning_acknowledged:
        raise HTTPException(
            status_code=422,
            detail="Запись с помехами: подтвердите, что видели предупреждение",
        )
    operations = [item.strip() for item in edit.operations if item.strip()]
    if not edit.conclusion.strip() or not operations:
        raise HTTPException(status_code=422, detail="В заявке нужны диагноз и хотя бы одна работа")
    chat.draft = chat.draft.model_copy(update={
        "conclusion": edit.conclusion.strip(),
        "urgency": edit.urgency,
        "operations": operations,
        "spare_parts": [item.strip() for item in edit.spare_parts if item.strip()],
    })
    chat.draft_confirmed = True
    await registry.save(chat)
    return TicketState(draft=chat.draft, confirmed=True, ticket_number=chat.ticket_number)
