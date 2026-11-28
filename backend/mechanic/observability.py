"""Наблюдаемость: трейсы в Phoenix (OpenTelemetry, OTLP HTTP) и логи строками JSON с номером трейса.

DeepSeek Harness трейсов не отдаёт: модель вызывает его процесс, а сервис получает готовые
сообщения модели с расходом токенов. Поэтому трейс хода собирается здесь, из событий хода:
корень — ход чата, под ним вызовы модели (по сообщениям харнесса) и инструменты. Шаги
инструментов пишет сам MCP-сервер, в том числе шаги поиска: отбор, реранкер, судья.

Атрибуты — по соглашениям OpenInference: по ним Phoenix различает виды шагов, считает
токены и стоимость и собирает ходы одного чата в сессию.

Без адреса приёмника (TRACES_URL пустой) трейсы не собираются: OpenTelemetry отдаёт
пустые шаги, и код сервиса от этого не меняется.
"""

import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, Status, StatusCode
from opentelemetry.util.types import AttributeValue

# Проект в Phoenix, куда попадают трейсы сервиса и его консольных команд.
PROJECT_NAME = "mechanic"
# Поставщик модели: по нему и названию модели Phoenix находит цену.
PROVIDER = "deepseek"
JSON_MIME = "application/json"

tracer = trace.get_tracer("mechanic")


def setup_tracing(traces_url: str, service: str) -> TracerProvider | None:
    """Отправка трейсов в приёмник OTLP HTTP пачками в фоновом потоке. Пустой адрес — без трейсов.

    Недоступный приёмник ход не задерживает: пачка не уходит и отбрасывается. Заголовки
    авторизации, если они нужны приёмнику, берутся из OTEL_EXPORTER_OTLP_TRACES_HEADERS.
    """
    if not traces_url:
        return None
    provider = TracerProvider(resource=Resource.create({
        "service.name": service, "openinference.project.name": PROJECT_NAME,
    }))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_url)))
    trace.set_tracer_provider(provider)
    return provider


def span_kind(kind: OpenInferenceSpanKindValues) -> dict[str, AttributeValue]:
    return {SpanAttributes.OPENINFERENCE_SPAN_KIND: kind.value}


def json_value(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def llm_attributes(
    model: str, input_tokens: int, cache_read_tokens: int, output_tokens: int,
) -> dict[str, AttributeValue]:
    """Вызов модели: название, поставщик и токены. input_tokens — некэшированный ввод, без кэша."""
    prompt = input_tokens + cache_read_tokens
    return span_kind(OpenInferenceSpanKindValues.LLM) | {
        SpanAttributes.LLM_MODEL_NAME: model,
        SpanAttributes.LLM_PROVIDER: PROVIDER,
        SpanAttributes.LLM_TOKEN_COUNT_PROMPT: prompt,
        SpanAttributes.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ: cache_read_tokens,
        SpanAttributes.LLM_TOKEN_COUNT_COMPLETION: output_tokens,
        SpanAttributes.LLM_TOKEN_COUNT_TOTAL: prompt + output_tokens,
    }


def set_output(span: Span, value: str, mime: str = "text/plain") -> None:
    span.set_attribute(SpanAttributes.OUTPUT_VALUE, value)
    span.set_attribute(SpanAttributes.OUTPUT_MIME_TYPE, mime)


class TurnSpans:
    """Идущие ходы чатов: по ним шаги MCP-сервера встают в трейс своего хода.

    Харнесс вызывает инструменты по HTTP без заголовка трейса, но с номером чата, а у
    чата одновременно идёт не больше одного хода. Инструмент вне хода начинает свой трейс.
    """

    def __init__(self) -> None:
        self._spans: dict[str, Span] = {}

    def begin(self, chat_id: str, span: Span) -> None:
        self._spans[chat_id] = span

    def end(self, chat_id: str) -> None:
        self._spans.pop(chat_id, None)

    def _context(self, chat_id: str) -> Context:
        span = self._spans.get(chat_id)
        return trace.set_span_in_context(span) if span is not None else Context()

    @contextmanager
    def tool(self, chat_id: str, name: str, arguments: dict[str, object]) -> Iterator[Span]:
        """Шаг инструмента в трейсе хода чата. Ошибка инструмента помечает шаг ошибкой."""
        attributes = span_kind(OpenInferenceSpanKindValues.TOOL) | {
            SpanAttributes.TOOL_NAME: name,
            SpanAttributes.INPUT_VALUE: json_value(arguments),
            SpanAttributes.INPUT_MIME_TYPE: JSON_MIME,
            SpanAttributes.SESSION_ID: chat_id,
        }
        with tracer.start_as_current_span(name, context=self._context(chat_id), attributes=attributes) as span:
            yield span


class TurnTrace:
    """Трейс одного хода чата: корневой шаг и вызовы модели по сообщениям харнесса.

    Сообщение модели приходит готовым, когда вызов уже закончился. Начало вызова — момент,
    когда модель получила всё для ответа: начало хода или последний результат инструмента.
    Вход вызова — то, что пришло модели с её прошлого ответа: сообщение механика или
    результаты инструментов; системный промпт и история чата в трейс не пишутся.
    """

    def __init__(self, chat_id: str, content: str, model: str, metadata: dict[str, object]) -> None:
        self._model = model
        attributes = span_kind(OpenInferenceSpanKindValues.AGENT) | {
            SpanAttributes.SESSION_ID: chat_id,
            SpanAttributes.INPUT_VALUE: content,
            SpanAttributes.METADATA: json_value(metadata),
        }
        # Ход — всегда свой трейс, а не шаг внутри запроса, которым его начали.
        self.span = tracer.start_span("ход чата", context=Context(), attributes=attributes)
        self._context = trace.set_span_in_context(self.span)
        self._mark = time.time_ns()
        self._pending: list[str] = [content]
        # Последний текстовый ответ модели механику: выход хода и то, по чему сверяются ссылки.
        self.answer = ""

    def model_message(self, blocks: list[dict[str, object]], usage: dict[str, object]) -> None:
        now = time.time_ns()
        # Блоки сообщения харнесса: reasoning и text — с текстом, tool-call — с именем и аргументами строкой JSON.
        output = [
            {"type": "tool-call", "name": block.get("name"), "arguments": block.get("arguments")}
            if block.get("type") == "tool-call" else {"type": block.get("type"), "text": block.get("text")}
            for block in blocks
        ]
        attributes = llm_attributes(
            self._model, _int(usage.get("inputTokens")), _int(usage.get("cacheReadTokens")),
            _int(usage.get("outputTokens")),
        ) | {
            SpanAttributes.INPUT_VALUE: "\n\n".join(self._pending),
            SpanAttributes.OUTPUT_VALUE: json_value(output),
            SpanAttributes.OUTPUT_MIME_TYPE: JSON_MIME,
        }
        span = tracer.start_span("вызов модели", context=self._context, start_time=self._mark, attributes=attributes)
        span.end(end_time=now)
        self._mark = now
        self._pending = []

    def tool_result(self, text: str) -> None:
        """Результат инструмента ушёл модели: с этого момента она готовит следующий ответ."""
        self._mark = time.time_ns()
        self._pending.append(text)

    def citations(self, linked: int, confirmed: int) -> None:
        """Сверка ссылок ответа с найденными страницами."""
        span = tracer.start_span("сверка ссылок", context=self._context, attributes=span_kind(
            OpenInferenceSpanKindValues.GUARDRAIL,
        ) | {"mechanic.links": linked, "mechanic.sources_confirmed": confirmed})
        span.end()

    def finish(self, outcome: str, totals: dict[str, int]) -> None:
        """Закрыть ход: исход и расход из статистики хода, ответ механику — выход хода."""
        self.span.set_attributes({f"mechanic.{name}": value for name, value in totals.items()})
        self.span.set_attribute("mechanic.outcome", outcome)
        if self.answer:
            set_output(self.span, self.answer, "text/markdown")
        if outcome != "completed":
            self.span.set_status(Status(StatusCode.ERROR, outcome))
        self.span.end()


def _int(value: object) -> int:
    return value if isinstance(value, int) else 0


class JsonFormatter(logging.Formatter):
    """Строка лога — объект JSON. Номер трейса и шага — из текущего шага OpenTelemetry."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        context = trace.get_current_span().get_span_context()
        if context.is_valid:
            entry["trace_id"] = format(context.trace_id, "032x")
            entry["span_id"] = format(context.span_id, "016x")
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def setup_json_logging() -> None:
    """Все логи процесса, в том числе uvicorn и MCP, — строками JSON в stdout."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
