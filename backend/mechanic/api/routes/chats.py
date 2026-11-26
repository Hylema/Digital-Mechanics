"""Чат с агентом: создание чата по проверке машины, чаты машины, закрытие, лента и ход потоком событий (SSE)."""

from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse

from mechanic.agent.harness import TurnInProgressError
from mechanic.api.lookups import chat_or_404, vehicle_or_404
from mechanic.api.schemas import (
    ChatCreateRequest, ChatFeed, ChatSummary, MessageRequest, MinimizeRequest, VehicleChats,
)
from mechanic.api.services import harness, registry
from mechanic.storage.chats import UnknownSessionError

router = APIRouter()


@router.post("/chats", status_code=201, summary="Начать чат по проверке машины: последней или из истории")
async def create_chat(request: ChatCreateRequest) -> ChatSummary:
    """Чат закрепляет машину и проверку: результат по ней агент получает сам инструментом диагностики."""
    vehicle_id = vehicle_or_404(request.vehicle_id).vehicle_id
    try:
        chat = await registry.create(vehicle_id, request.session_id)
    except UnknownSessionError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return ChatSummary.of(chat.overview(), running=False)


@router.get("/vehicles/{vehicle_id}/chats", summary="Открытые чаты машины, новые первыми")
async def list_vehicle_chats(vehicle_id: str) -> list[ChatSummary]:
    chats = await registry.vehicle_chats(vehicle_or_404(vehicle_id).vehicle_id)
    return [ChatSummary.of(chat, running=harness.is_running(chat.chat_id)) for chat in chats]


@router.get("/chats/by-vehicle", summary="Открытые чаты по машинам: для значков в списке машин")
async def chats_by_vehicle() -> list[VehicleChats]:
    running = harness.running_chats()
    result: dict[str, VehicleChats] = {}
    for chat in await registry.open_chats():
        item = result.setdefault(
            chat.vehicle_id, VehicleChats(vehicle_id=chat.vehicle_id, open_chats=0, running=False, tickets=0),
        )
        item.open_chats += 1
        item.running = item.running or chat.chat_id in running
        item.tickets += chat.has_ticket
    return list(result.values())


@router.post("/chats/{chat_id}/minimize", status_code=204, summary="Свернуть вкладку чата или вернуть её")
async def minimize_chat(chat_id: str, request: MinimizeRequest) -> Response:
    chat = await chat_or_404(chat_id)
    await registry.set_minimized(chat.chat_id, request.minimized)
    return Response(status_code=204)


@router.delete("/chats/{chat_id}", status_code=204, summary="Удалить чат: он пропадает из интерфейса")
async def close_chat(chat_id: str) -> Response:
    chat = await chat_or_404(chat_id)
    if harness.is_running(chat.chat_id):
        raise HTTPException(status_code=409, detail="Агент ещё отвечает в этом чате")
    await registry.close(chat.chat_id)
    await harness.stop(chat.chat_id)
    return Response(status_code=204)


@router.get("/chats/{chat_id}/messages", summary="Лента чата: сообщения механика, шаги и ответы агента, заявка")
async def get_chat_feed(chat_id: str) -> ChatFeed:
    chat = await chat_or_404(chat_id)
    return ChatFeed(events=await registry.events(chat.chat_id), running=harness.is_running(chat.chat_id))


@router.post("/chats/{chat_id}/messages", summary="Отправить сообщение и получить поток событий хода (SSE)")
async def send_message(chat_id: str, request: MessageRequest) -> StreamingResponse:
    chat = await chat_or_404(chat_id)
    try:
        events = harness.run_turn(
            chat, request.content, hidden=request.hidden, language=request.language, images=request.images,
        )
    except TurnInProgressError as error:
        raise HTTPException(status_code=409, detail="Агент ещё отвечает в этом чате") from error

    async def stream() -> AsyncIterator[str]:
        async for event in events:
            yield f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
