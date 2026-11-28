"""Запуск сервиса: python -m mechanic

Запускать именно так, а не голым uvicorn: процессы харнесса держат открытое
соединение с нашим MCP-сервером, и без срока на мягкое завершение uvicorn ждёт
его закрытия бесконечно — сервис не останавливается по SIGTERM и продолжает
держать блокировку поискового индекса.

С LOG_FORMAT=json все логи процесса, в том числе uvicorn, alembic и MCP, идут
строками JSON с номером трейса: так их читает сервер.
"""

import uvicorn

from mechanic.observability import setup_json_logging
from mechanic.settings import Settings

# Сколько ждать открытые соединения при остановке, прежде чем их оборвать.
GRACEFUL_SHUTDOWN_SECONDS = 2


def main() -> None:
    settings = Settings()
    json_logs = settings.log_format == "json"
    if json_logs:
        setup_json_logging()
    # Приложение импортируется после настройки логов: при импорте уже пишут alembic и MCP,
    # а MCP-сервер не трогает логи, если они уже настроены.
    from mechanic.api.app import app

    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
        # Без своей настройки логов uvicorn пишет через корневой логгер, то есть тоже JSON.
        log_config=None if json_logs else uvicorn.config.LOGGING_CONFIG,
    )


if __name__ == "__main__":
    main()
