"""Запуск сервиса: python -m mechanic

Запускать именно так, а не голым uvicorn: процессы харнесса держат открытое
соединение с нашим MCP-сервером, и без срока на мягкое завершение uvicorn ждёт
его закрытия бесконечно — сервис не останавливается по SIGTERM и продолжает
держать блокировку поискового индекса.
"""

import uvicorn

from mechanic.api.app import app
from mechanic.api.services import settings

# Сколько ждать открытые соединения при остановке, прежде чем их оборвать.
GRACEFUL_SHUTDOWN_SECONDS = 2


def main() -> None:
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


if __name__ == "__main__":
    main()
