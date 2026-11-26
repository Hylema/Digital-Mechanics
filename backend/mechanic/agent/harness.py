"""Агент на DeepSeek Harness: процесс харнесса на каждый чат и ход как поток событий.

Харнесс — отдельный процесс `dsh --profile sdk-minimal`, с которым Python SDK
(`deepseek-harness-sdk`) говорит по JSON-RPC через stdio. Состав агента — штатный
профиль sdk-minimal плюс наш патч `harness/mechanic.patch.yml`: без shell, с
нашим системным промптом и нашим MCP-сервером как единственным набором тулов.

Процесс поднимается на каждый чат: системный промпт (карточка машины) и
заголовок чата для MCP задаются переменными окружения процесса. История чата
живёт в jsonl-сессии харнесса под идентификатором чата.

Данные сервис за модель не собирает: результат диагностики, историю и страницы
руководств агент получает сам инструментами (F5 ТЗ v6).

SDK синхронный: ход выполняется в отдельном потоке, уведомления `session.event`
перекладываются в очередь event loop'а и превращаются в наши события. Ответ
модели приходит готовыми сообщениями, не посимвольно.

Прерывания хода в протоколе SDK нет — только остановка процесса, и лимита
шагов у харнесса тоже нет. Поэтому ход ограничен по времени: по истечении срока
процесс чата останавливается. После остановки процесса или перезапуска сервиса
чат продолжается: его сессия возобновляется из jsonl.

Ход идёт фоновой задачей, а поток ответа интерфейсу только читает его события:
обрыв потока (перезагрузка страницы) ход не прерывает. События хода по мере
появления дописываются в ленту чата в базе — по ней интерфейс показывает
переписку при открытии чата. Одновременно у чата идёт не больше одного хода.

Расход каждого хода (время, вызовы модели и тулов, токены) пишется в базу.
"""

import asyncio
import dataclasses
import json
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from deepseek_harness import DeepSeekHarness, DeepSeekHarnessConfig
from deepseek_harness.models import Notification

from mechanic.agent.citations import cite
from mechanic.agent.events import (
    FEED_EVENT_TYPES,
    AgentEvent,
    DoneEvent,
    ErrorEvent,
    SourcesEvent,
    ThinkingEvent,
    TokenEvent,
    ToolEndEvent,
    ToolStartEvent,
    UserEvent,
)
from mechanic.agent.prompts import build_system_prompt
from mechanic.agent.tools import MCP_TOOL_PREFIX
from mechanic.manuals.search import ManualSearch
from mechanic.languages import DEFAULT_LANGUAGE, LANGUAGES
from mechanic.settings import Settings
from mechanic.storage.chats import ChatRegistry, ChatSession, TurnStats

logger = logging.getLogger(__name__)

HARNESS_PROFILE = "sdk-minimal"

# Маркер очереди: поток с ходом завершился.
_RUN_FINISHED = object()


def _with_language(content: str, language: str) -> str:
    """Сообщение для модели с пометкой языка ответа. Русский — без пометки, как в промпте."""
    if language == DEFAULT_LANGUAGE:
        return content
    return f"<язык_ответа>{LANGUAGES[language]}</язык_ответа>\n{content}"


def _with_images(text: str, images: list[str]) -> str | list[dict[str, object]]:
    """Сообщение харнессу: текст, а с фото — блоки «текст + изображения» (модель deepseek-flash их видит)."""
    if not images:
        return text
    return [{"type": "text", "text": text}] + [
        {"type": "image", "data": image, "mimeType": "image/jpeg"} for image in images
    ]


@dataclass
class _ChatRuntime:
    """Процесс харнесса одного чата."""

    harness: DeepSeekHarness
    # Ходы одного чата идут строго по очереди.
    turn_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class TurnInProgressError(Exception):
    """У чата уже идёт ход: следующее сообщение — после его конца."""


class _TurnFeed:
    """События одного хода: их добавляет фоновая задача хода, читает поток ответа интерфейсу."""

    def __init__(self) -> None:
        self._events: list[AgentEvent] = []
        self._finished = False
        self._changed = asyncio.Condition()

    async def push(self, event: AgentEvent) -> None:
        async with self._changed:
            self._events.append(event)
            self._changed.notify_all()

    async def finish(self) -> None:
        async with self._changed:
            self._finished = True
            self._changed.notify_all()

    async def follow(self) -> AsyncIterator[AgentEvent]:
        """События хода с начала и до конца хода."""
        sent = 0
        while True:
            async with self._changed:
                await self._changed.wait_for(lambda: sent < len(self._events) or self._finished)
                fresh = self._events[sent:]
                finished = self._finished
            sent += len(fresh)
            for event in fresh:
                yield event
            if finished:
                return


class HarnessFactory:
    """Собирает харнесс для чата. Сама создаётся один раз при старте сервиса.

    Общая для всех чатов конфигурация (модель, ключ, профиль, патч, папки)
    собирается здесь один раз. От чата к чату отличается только окружение
    процесса: файл системного промпта и номер чата для MCP. Оба значения харнесс
    читает при старте процесса, поэтому процесс у каждого чата свой.
    """

    def __init__(self, settings: Settings) -> None:
        self._mcp_url = settings.mcp_url
        self._prompts_dir = settings.dsh_home / "prompts"
        workspace = settings.dsh_home / "workspace"
        self._prompts_dir.mkdir(parents=True, exist_ok=True)
        workspace.mkdir(parents=True, exist_ok=True)
        self._config = DeepSeekHarnessConfig(
            provider=settings.provider,
            model=settings.model,
            reasoning_effort=settings.reasoning_effort or None,
            max_tokens=settings.max_tokens,
            api_key=settings.deepseek_api_key,
            profile=HARNESS_PROFILE,
            patches=(str(settings.harness_patch),),
            dsh_home=str(settings.dsh_home),
            cwd=str(workspace),
        )

    def create(self, chat: ChatSession) -> DeepSeekHarness:
        """Харнесс чата: процесс ещё не запущен, его поднимает `start()`."""
        # Промпт передаём файлом: в него подставлена карточка машины этого чата.
        prompt_file = self._prompts_dir / f"{chat.chat_id}.md"
        prompt_file.write_text(build_system_prompt(chat.vehicle, chat.session(), date.today()), encoding="utf-8")
        return DeepSeekHarness(dataclasses.replace(self._config, env={
            "MECHANIC_SYSTEM_PROMPT_FILE": str(prompt_file),
            "MECHANIC_MCP_URL": self._mcp_url,
            "MECHANIC_CHAT_ID": chat.chat_id,
        }))


class HarnessService:
    """Ведёт ходы чатов и держит запущенные процессы харнесса: по одному на открытый чат."""

    def __init__(
        self, settings: Settings, registry: ChatRegistry, factory: HarnessFactory, manuals: ManualSearch,
    ) -> None:
        self._settings = settings
        self._registry = registry
        self._factory = factory
        # Страницы руководств: по ним ссылки ответа становятся сносками с выделенным местом.
        self._manuals = manuals
        # Процесс чата создаётся на первом сообщении и переиспользуется на следующих.
        self._runtimes: dict[str, _ChatRuntime] = {}
        # Идущие ходы: фоновая задача по чату.
        self._turns: dict[str, asyncio.Task[None]] = {}

    def running_chats(self) -> set[str]:
        """Чаты, в которых сейчас идёт ход."""
        return set(self._turns)

    def is_running(self, chat_id: str) -> bool:
        """Идёт ли сейчас ход чата."""
        return chat_id in self._turns

    def run_turn(
        self, chat: ChatSession, content: str, hidden: bool = False, language: str = DEFAULT_LANGUAGE,
        images: list[str] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """Начать ход с сообщением механика и отдавать его события по мере появления.

        Ход идёт фоновой задачей: если читатель событий отвалился, ход доходит до
        конца и дописывает ленту чата. Если у чата уже идёт ход — TurnInProgressError.
        """
        if self.is_running(chat.chat_id):
            raise TurnInProgressError(chat.chat_id)
        feed = _TurnFeed()
        self._turns[chat.chat_id] = asyncio.create_task(
            self._drive_turn(chat, content, hidden, language, images or [], feed),
        )
        return feed.follow()

    async def _drive_turn(
        self, chat: ChatSession, content: str, hidden: bool, language: str, images: list[str], feed: _TurnFeed,
    ) -> None:
        stats = TurnStats(started_at=datetime.now(timezone.utc))
        started = time.monotonic()
        try:
            # Служебная просьба получить и разобрать результат (её шлёт кнопка) в ленту не пишется.
            if not hidden:
                await self._registry.add_event(chat.chat_id, UserEvent(content=content, images=len(images)))
            message = _with_images(_with_language(content, language), images)
            async for event in self._turn_events(chat, message, stats):
                if isinstance(event, FEED_EVENT_TYPES):
                    await self._registry.add_event(chat.chat_id, event)
                await feed.push(event)
        except Exception as error:
            logger.exception("ход чата %s прервался", chat.chat_id)
            await feed.push(ErrorEvent(message=f"Ход прервался: {error}"))
        finally:
            # Расход пишем при любом исходе.
            stats.duration_ms = int((time.monotonic() - started) * 1000)
            await self._registry.record_turn(chat.chat_id, stats)
            del self._turns[chat.chat_id]
            await feed.finish()

    async def _turn_events(
        self, chat: ChatSession, message: str | list[dict[str, object]], stats: TurnStats,
    ) -> AsyncIterator[AgentEvent]:
        try:
            runtime = await self._runtime(chat)
            # Сообщение принято: с этого момента у чата есть история в сессии харнесса.
            chat.turns += 1
            await self._registry.save(chat)
        except Exception as error:
            logger.exception("харнесс не запустился для чата %s", chat.chat_id)
            yield ErrorEvent(message=f"Агент не запустился: {error}")
            return

        async with runtime.turn_lock:
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[object] = asyncio.Queue()
            # Последний текстовый ответ хода: по нему собираются источники.
            answer = ""

            def on_notification(notification: Notification) -> None:
                # Зовётся из рабочего потока SDK — перекладываем в loop потокобезопасно.
                loop.call_soon_threadsafe(queue.put_nowait, notification)

            run = loop.run_in_executor(
                None,
                lambda: runtime.harness.run(message, session_id=chat.chat_id, on_notification=on_notification),
            )
            run.add_done_callback(lambda _future: loop.call_soon_threadsafe(queue.put_nowait, _RUN_FINISHED))

            deadline = loop.time() + self._settings.turn_timeout_seconds
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=max(0.0, deadline - loop.time()))
                except TimeoutError:
                    stats.outcome = "timeout"
                    logger.error("ход чата %s остановлен по сроку", chat.chat_id)
                    await self._stop(chat.chat_id)
                    yield ErrorEvent(
                        message=f"Агент не уложился в {self._settings.turn_timeout_seconds:g} с, ход остановлен. "
                        "Повтори вопрос."
                    )
                    return
                if item is _RUN_FINISHED:
                    break
                if isinstance(item, Notification):
                    _count_usage(chat.chat_id, item, stats)
                    for event in _map_notification(chat.chat_id, item):
                        if isinstance(event, TokenEvent):
                            answer = event.text
                        yield event

            try:
                result = run.result()
            except Exception as error:
                logger.exception("ход чата %s упал", chat.chat_id)
                yield ErrorEvent(message=f"Ход прервался: {error}")
                return
            if result.finish_reason == "completed":
                stats.outcome = "completed"
                engine = chat.vehicle.engine_model
                sources, citations, markers = cite(
                    answer, chat.seen_sources, lambda document, page: self._manuals.read_page(engine, document, page),
                )
                if sources:
                    yield SourcesEvent(sources=sources, citations=citations, markers=markers)
                yield DoneEvent()
            else:
                detail = _turn_error(result.events)
                logger.error("ход чата %s не завершился: %s %s", chat.chat_id, result.finish_reason, detail)
                yield ErrorEvent(message=f"Ход не завершился ({result.finish_reason}): {detail}")

    async def stop(self, chat_id: str) -> None:
        """Остановить процесс харнесса закрытого чата."""
        await self._stop(chat_id)

    async def _evict_idle(self) -> None:
        """Освободить место под новый процесс: остановить давно не использовавшиеся простаивающие."""
        for chat_id, runtime in list(self._runtimes.items()):
            if len(self._runtimes) < self._settings.max_chat_processes:
                return
            if not runtime.turn_lock.locked():
                await self._stop(chat_id)

    async def _stop(self, chat_id: str) -> None:
        """Остановить процесс харнесса чата. История остаётся в jsonl-сессии:
        следующее сообщение поднимет новый процесс и возобновит её."""
        runtime = self._runtimes.pop(chat_id, None)
        if runtime is not None:
            await asyncio.to_thread(runtime.harness.close)

    async def _runtime(self, chat: ChatSession) -> _ChatRuntime:
        existing = self._runtimes.get(chat.chat_id)
        if existing is not None:
            # Свежий доступ — в конец очереди на вытеснение.
            self._runtimes[chat.chat_id] = self._runtimes.pop(chat.chat_id)
            return existing
        await self._evict_idle()

        harness = self._factory.create(chat)
        # Старт процесса и initialize блокирующие. К ответу initialize харнесс уже
        # подключился к нашему MCP-серверу и зарегистрировал тулы.
        await asyncio.to_thread(harness.start)
        if chat.turns > 0:
            # У чата уже есть история в jsonl-сессии (сервис перезапускался):
            # без явного возобновления харнесс начал бы сессию с нуля.
            await asyncio.to_thread(harness.resume_session, chat.chat_id)
        runtime = _ChatRuntime(harness=harness)
        self._runtimes[chat.chat_id] = runtime
        logger.info("харнесс запущен для чата %s (модель %s)", chat.chat_id, self._settings.model)
        return runtime

    async def close_all(self) -> None:
        turns = list(self._turns.values())
        for turn in turns:
            turn.cancel()
        await asyncio.gather(*turns, return_exceptions=True)
        runtimes = list(self._runtimes.values())
        self._runtimes.clear()
        for runtime in runtimes:
            await asyncio.to_thread(runtime.harness.close)


def _map_notification(chat_id: str, notification: Notification) -> list[AgentEvent]:
    """Уведомление харнесса → наши события; неинтересные уведомления дают пустой список.

    Харнесс 0.2.2 отдаёт по SDK-каналу только готовые сообщения: ответ модели
    приходит целиком одним `assistant/message` (блоки размышления и текста), а
    не посимвольными дельтами.
    """
    payload = notification.payload
    if notification.method != "session.event" or payload.get("sessionId") != chat_id:
        return []
    event = payload.get("event")
    if not isinstance(event, dict):
        return []
    data = event.get("data")
    if not isinstance(data, dict):
        return []

    match event.get("type"):
        case "assistant/message":
            return _map_assistant_message(data.get("message"))
        case "tool/call":
            return [ToolStartEvent(
                call_id=str(data.get("callId", "")),
                name=str(data.get("name", "")).removeprefix(MCP_TOOL_PREFIX),
                input=_tool_input(data.get("arguments")),
            )]
        case "tool/result":
            return _map_tool_result(data.get("message"))
        case _:
            return []


def _count_usage(chat_id: str, notification: Notification, stats: TurnStats) -> None:
    """Учесть уведомление в расходе хода: вызовы модели и тулов, токены."""
    payload = notification.payload
    if notification.method != "session.event" or payload.get("sessionId") != chat_id:
        return
    event = payload.get("event")
    if not isinstance(event, dict):
        return
    data = event.get("data")
    if not isinstance(data, dict):
        return
    match event.get("type"):
        case "assistant/message":
            stats.model_calls += 1
            usage = data.get("usage")
            if isinstance(usage, dict):
                stats.input_tokens += _int(usage.get("inputTokens"))
                stats.cache_read_tokens += _int(usage.get("cacheReadTokens"))
                stats.output_tokens += _int(usage.get("outputTokens"))
        case "tool/call":
            stats.tool_calls += 1
        case "tool/result":
            message = data.get("message")
            if isinstance(message, dict) and message.get("isError"):
                stats.tool_errors += 1


def _int(value: object) -> int:
    return value if isinstance(value, int) else 0


def _blocks(message: object) -> list[dict[str, object]]:
    """Блоки содержимого сообщения харнесса."""
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict)]


def _map_assistant_message(message: object) -> list[AgentEvent]:
    blocks = _blocks(message)
    # Текст рядом с вызовом инструмента — реплика модели по ходу работы («сначала получу
    # результат»), часто на английском. Механику это не ответ: уходит в шаги агента.
    calls_tools = any(block.get("type") == "tool-call" for block in blocks)
    events: list[AgentEvent] = []
    for block in blocks:
        text = str(block.get("text", ""))
        if not text:
            continue
        match block.get("type"):
            case "reasoning":
                events.append(ThinkingEvent(text=text))
            case "text":
                events.append(ThinkingEvent(text=text) if calls_tools else TokenEvent(text=text))
    return events


def _map_tool_result(message: object) -> list[AgentEvent]:
    if not isinstance(message, dict):
        return []
    parts = [str(block.get("text", "")) for block in _blocks(message) if block.get("type") == "text"]
    return [ToolEndEvent(
        call_id=str(message.get("toolCallId", "")),
        result="\n".join(part for part in parts if part),
        is_error=bool(message.get("isError")),
    )]


def _turn_error(events: list[dict[str, object]]) -> str:
    """Причина неуспешного хода из последнего события turn/end: «КОД: сообщение»."""
    for event in reversed(events):
        if event.get("type") != "turn/end":
            continue
        data = event.get("data")
        reason = data.get("reason") if isinstance(data, dict) else None
        error = reason.get("error") if isinstance(reason, dict) else None
        if isinstance(error, dict):
            return f"{error.get('code', '')}: {error.get('message', '')}".removeprefix(": ")
        break
    return "причина не указана"


def _tool_input(arguments: object) -> dict[str, object]:
    """Аргументы вызова тула: харнесс отдаёт их JSON-строкой."""
    if isinstance(arguments, dict):
        return arguments
    if isinstance(arguments, str) and arguments:
        try:
            parsed = json.loads(arguments)
        except json.JSONDecodeError:
            return {"arguments": arguments}
        if isinstance(parsed, dict):
            return parsed
    return {}
