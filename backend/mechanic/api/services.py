"""Общие объекты сервиса: настройки, реестр чатов, клиенты внешних систем, агент, поиск.

Создаются один раз при импорте и живут, пока жив процесс. Маршруты берут их
отсюда, закрывает их `mechanic.api.app` при остановке сервиса.
"""

from typing import TYPE_CHECKING

from mechanic.agent.harness import HarnessFactory, HarnessService
from mechanic.agent.tools import build_mcp_server
from mechanic.integrations.clients import MlClient, ToirClient
from mechanic.manuals.judge import DeepSeekJudge
from mechanic.manuals.search import ManualSearch, StubManualSearch
from mechanic.observability import TurnSpans, setup_tracing
from mechanic.settings import Settings
from mechanic.speech import SpeechRecognizer
from mechanic.storage.chats import ChatRegistry
from mechanic.storage.db import Database

if TYPE_CHECKING:
    from mechanic.manuals.index import ManualIndex

settings = Settings()
# Трейсы ходов в Phoenix; без TRACES_URL не собираются.
tracing = setup_tracing(settings.traces_url, "mechanic-backend")
database = Database(settings.database_url)
registry = ChatRegistry(settings.vehicles_file, settings.fault_types_file, database)
ml = MlClient(settings.mock_ml_url)
toir = ToirClient(settings.mock_toir_url)
speech = SpeechRecognizer(settings.whisper_model, settings.models_dir)


def _build_index() -> "ManualIndex | None":
    """Индекс руководств — только в режиме index. Импорт здесь, чтобы в режиме
    заглушки не грузить Qdrant и модели эмбеддингов."""
    if settings.manual_search != "index":
        return None
    from mechanic.manuals.index import ManualIndex

    built = ManualIndex(
        settings.manuals_dir, settings.qdrant_path, settings.models_dir, settings.embedding_model,
        settings.reranker_model,
    )
    built.check_model()
    return built


def _build_manuals(built: "ManualIndex | None") -> ManualSearch:
    """Поиск агента: по индексу с судьёй, а без индекса — заглушка."""
    if built is None:
        return StubManualSearch()
    from mechanic.manuals.finder import ManualFinder

    return ManualFinder(built, judge)


# Индекс нужен и поиску агента, и выдаче PDF интерфейсу. В режиме заглушки его
# нет: PDF не отдаются, поиск возвращает условные фрагменты.
index = _build_index()
# Судья поиска читает найденное и решает, что отвечает на вопрос: вызов DeepSeek на каждый поиск.
judge = DeepSeekJudge(
    settings.deepseek_api_url, settings.deepseek_api_key, settings.judge_model, settings.judge_reasoning_effort,
    settings.judge_timeout_seconds,
)
manuals = _build_manuals(index)
# Идущие ходы: шаги инструментов MCP-сервера встают в трейс хода своего чата.
turn_spans = TurnSpans()
mcp = build_mcp_server(registry, ml, toir, manuals, turn_spans)
harness = HarnessService(settings, registry, HarnessFactory(settings, manuals), manuals, turn_spans)
