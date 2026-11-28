"""Настройки сервиса агента: читаются из переменных окружения и файла .env."""

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    deepseek_api_key: str
    provider: str = "deepseek-official"
    # Модель должна принимать изображения: агенту показываются страницы руководств.
    model: str = "deepseek-flash"
    # Уровень размышления адаптера (off | low | high | max); пусто — по умолчанию модели.
    reasoning_effort: str = ""
    max_tokens: int = 16384
    # Предел времени одного хода. Лимита шагов у харнесса нет, а прервать ход в его
    # протоколе нельзя: по истечении срока процесс чата останавливается.
    turn_timeout_seconds: float = 240.0
    # Сколько процессов харнесса держать одновременно (процесс на чат). Сверх предела
    # останавливается давно не использовавшийся; его чат возобновится при следующем сообщении.
    max_chat_processes: int = 8

    host: str = "127.0.0.1"
    port: int = 8200
    # Адреса интерфейса, которым разрешены запросы к API из браузера.
    cors_origins: list[str] = ["http://localhost:3100", "http://127.0.0.1:3100"]

    # Адреса ML-сервиса и ТОиР (F6 ТЗ): имена переменных как в .env.example заказчика.
    mock_ml_url: str = "http://127.0.0.1:8001"
    mock_toir_url: str = "http://127.0.0.1:8002"
    # Парк и справочник неисправностей из материалов заказчика (папка заглушек).
    vehicles_file: Path = BACKEND_DIR.parent / "mocks" / "data" / "vehicles.json"
    fault_types_file: Path = BACKEND_DIR.parent / "mocks" / "data" / "fault_types.json"

    # База чатов: PostgreSQL. Схему ведут миграции из backend/migrations,
    # новые накатываются при старте сервиса.
    database_url: str = "postgresql+psycopg://mechanic:mechanic@127.0.0.1:5434/mechanic"

    # Данные сервиса на диске: PDF руководств и поисковый индекс.
    data_dir: Path = BACKEND_DIR / "data"
    # Поиск по руководствам: stub — условные фрагменты без содержания; index —
    # встроенный Qdrant по PDF из data/manuals. Включается в .env (MANUAL_SEARCH=index).
    manual_search: Literal["index", "stub"] = "stub"
    # Модель плотных эмбеддингов (fastembed, считается локально). После смены индекс пересобирается.
    embedding_model: str = "intfloat/multilingual-e5-large"
    # Реранкер (fastembed): сортирует кандидатов поиска, когда их больше, чем читает судья, и лишних
    # отсекает (решение 28.11). На процессоре это около 0,2 с на кандидата. Пустая строка — без
    # реранкера: лишние отсекаются по порядку отбора. bge-reranker-v2-m3 (Apache-2.0) выбран на
    # эталоне 22.11: порядок как у jina-reranker-v2, лицензия позволяет коммерческое использование.
    reranker_model: str = "BAAI/bge-reranker-v2-m3-int8"
    # Судья поиска (решение 28.11): модель DeepSeek читает вопрос и всех кандидатов сразу и решает,
    # какие отвечают. Платно: один вызов на каждый поиск. Рассуждение выключено (none): судье нужна
    # скорость, ответ — JSON. Тот же адрес API нужен описаниям рисунков (mechanic.cli.describe_figures).
    deepseek_api_url: str = "https://api.deepseek.com"
    judge_model: str = "deepseek-flash"
    judge_reasoning_effort: str = "none"
    judge_timeout_seconds: float = 90.0
    # Модель распознавания голосового ввода (faster-whisper): small — компромисс скорости на
    # процессоре и качества для русского, языков СНГ и хинди. Скачивается при первой записи.
    whisper_model: str = "small"

    # Приёмник трейсов OpenTelemetry (OTLP HTTP): Phoenix, например http://127.0.0.1:6006/v1/traces.
    # Пусто — трейсы не собираются.
    traces_url: str = ""
    # Логи: text — как раньше, для работы на машине; json — строка JSON с номером трейса, для сервера.
    log_format: Literal["text", "json"] = "text"

    # Домашняя папка харнесса: профиль, jsonl-сессии, системные промпты чатов.
    dsh_home: Path = BACKEND_DIR / ".dsh-home"
    # Патч профиля sdk-minimal: наши отличия от штатного минимального агента.
    harness_patch: Path = BACKEND_DIR / "harness" / "mechanic.patch.yml"

    @property
    def mcp_url(self) -> str:
        """Адрес нашего MCP-сервера, как его видит процесс харнесса. Харнесс работает
        рядом с сервисом, на той же машине или в том же контейнере."""
        return f"http://127.0.0.1:{self.port}/mcp"

    @property
    def models_dir(self) -> Path:
        """Скачанные модели поиска (эмбеддинги, реранкер): общие для запуска на машине и в контейнере."""
        return self.data_dir / "models"

    @property
    def manuals_dir(self) -> Path:
        """PDF руководств и manifest.json с их описанием."""
        return self.data_dir / "manuals"

    @property
    def qdrant_path(self) -> Path:
        return self.data_dir / "qdrant"
