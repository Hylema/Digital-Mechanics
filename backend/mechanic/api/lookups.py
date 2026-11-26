"""Поиск чата и машины по идентификатору из адреса запроса: нет такого — ответ 404."""

from fastapi import HTTPException

from mechanic.api.services import registry
from mechanic.domain import Vehicle
from mechanic.storage.chats import ChatSession, UnknownChatError, UnknownVehicleError


async def chat_or_404(chat_id: str) -> ChatSession:
    try:
        return await registry.get(chat_id)
    except UnknownChatError as error:
        raise HTTPException(status_code=404, detail=f"Чат {chat_id} не найден") from error


def vehicle_or_404(vehicle_id: str) -> Vehicle:
    try:
        return registry.vehicle(vehicle_id)
    except UnknownVehicleError as error:
        raise HTTPException(status_code=404, detail=f"Машина {vehicle_id} не найдена") from error
