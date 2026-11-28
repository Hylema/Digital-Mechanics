"""HTTP-сервис «Цифрового механика».

Единственный бэкенд интерфейса: парк и история проверок, чаты с агентом, заявка,
страницы руководств. В заглушки ML-сервиса и ТОиР ходит только он. В этом же
процессе живёт MCP-сервер с инструментами, к которому подключаются процессы
харнесса.

Запуск: python -m mechanic
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from mechanic.api import services
from mechanic.api.routes import chats, manuals, reports, speech, system, tickets, vehicles
from mechanic.api.routes.speech import MAX_AUDIO_BYTES
from mechanic.storage.migrate import upgrade_to_latest


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # Схема базы доводится до последней версии до первого запроса.
    await asyncio.to_thread(upgrade_to_latest, services.settings.database_url)
    # Менеджер сессий MCP живёт, пока жив сервис.
    async with services.mcp.session_manager.run():
        yield
    await services.harness.close_all()
    await services.ml.close()
    await services.toir.close()
    await services.judge.close()
    if services.index is not None:
        services.index.close()
    await services.database.dispose()
    # Последняя пачка трейсов уходит в Phoenix до выхода.
    if services.tracing is not None:
        services.tracing.shutdown()


# Своя телеметрия FastAPI (шаг на каждый HTTP-запрос) выключена: трейсы — по ходам агента,
# а опрос ленты чата раз в полторы секунды и вызовы /mcp засоряли бы их.
app = FastAPI(
    title="Цифровой механик", version="0.1.0", lifespan=lifespan,
    telemetry={"tracing": False, "metrics": False, "logs": False},
)
app.add_middleware(
    CORSMiddleware, allow_origins=services.settings.cors_origins, allow_methods=["*"], allow_headers=["*"],
)

@app.middleware("http")
async def limit_speech_upload(request: Request, call_next):  # type: ignore[no-untyped-def]
    """Запись больше предела отклоняется по заголовку, до приёма тела: иначе Starlette сначала пишет её на диск."""
    if request.url.path == "/speech":
        length = request.headers.get("content-length")
        if length is None or not length.isdigit() or int(length) > MAX_AUDIO_BYTES + 64 * 1024:
            return JSONResponse(status_code=413, content={"detail": "Запись слишком длинная или без размера"})
    return await call_next(request)


for module in (system, vehicles, chats, tickets, manuals, speech, reports):
    app.include_router(module.router)

# MCP-сервер монтируется последним, в корень: его путь /mcp не пересекается с API.
# К нему ходят только процессы харнесса с этой же машины: запросы с чужим Host отклоняются.
app.mount("/", services.mcp.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1"))
