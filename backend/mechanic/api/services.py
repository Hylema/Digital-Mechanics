"""Общие объекты сервиса: настройки, реестр чатов, клиенты внешних систем, агент, поиск.

Создаются один раз при импорте и живут, пока жив процесс. Маршруты берут их
отсюда, закрывает их `mechanic.api.app` при остановке сервиса.
"""

from typing import TYPE_CHECKING

from mechanic.agent.harness import HarnessFactory, HarnessService
from mechanic.agent.tools import build_mcp_server
from mechanic.integrations.clients import MlClient, ToirClient
from mechanic.manuals.search import ManualSearch, StubManualSearch
from mechanic.settings import Settings
from mechanic.speech import SpeechRecognizer
from mechanic.storage.chats import ChatRegistry
from mechanic.storage.db import Database

if TYPE_CHECKING:
    from mechanic.manuals.index import ManualIndex

settings = Settings()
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


# Индекс нужен и поиску агента, и выдаче PDF интерфейсу. В режиме заглушки его
# нет: PDF не отдаются, поиск возвращает условные фрагменты.
index = _build_index()
manuals: ManualSearch = index if index is not None else StubManualSearch()
mcp = build_mcp_server(registry, ml, toir, manuals)
harness = HarnessService(settings, registry, HarnessFactory(settings), manuals)
