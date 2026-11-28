"""Трейсы хода и логи JSON: шаги, их вложенность и атрибуты OpenInference. Без модели и без Phoenix."""

import json
import logging

import pytest
from mcp.server.mcpserver.exceptions import ToolError
from openinference.semconv.trace import SpanAttributes
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from mechanic.agent.harness import _session_event, _trace_event
from mechanic.observability import JsonFormatter, TurnSpans, TurnTrace, tracer

EXPORTER = InMemorySpanExporter()
_provider = TracerProvider()
_provider.add_span_processor(SimpleSpanProcessor(EXPORTER))
trace.set_tracer_provider(_provider)


@pytest.fixture(autouse=True)
def _clean() -> None:
    EXPORTER.clear()


def _spans(name: str) -> list[ReadableSpan]:
    return [span for span in EXPORTER.get_finished_spans() if span.name == name]


def test_turn_trace_model_calls_tools_and_answer() -> None:
    spans = TurnSpans()
    turn = TurnTrace("chat-1", "какие зазоры на клапанах?", "deepseek-flash", {"engine": "ЯМЗ-536"})
    spans.begin("chat-1", turn.span)
    _trace_event("assistant/message", {
        "message": {"content": [
            {"type": "reasoning", "text": "надо искать"},
            {"type": "tool-call", "id": "call-1", "name": "mcp__mechanic__search_manual", "arguments": "{}"},
        ]},
        "usage": {"inputTokens": 1000, "cacheReadTokens": 9000, "outputTokens": 200},
    }, turn)
    with spans.tool("chat-1", "search_manual", {"question": "зазоры"}):
        with tracer.start_as_current_span("судья поиска"):
            pass
    _trace_event("tool/result", {
        "message": {"toolCallId": "call-1", "content": [{"type": "text", "text": "впуск 0,30-0,40 мм"}]},
    }, turn)
    _trace_event("assistant/message", {
        "message": {"content": [{"type": "text", "text": "Впускные 0,30–0,40 мм"}]},
        "usage": {"inputTokens": 300, "cacheReadTokens": 10000, "outputTokens": 50},
    }, turn)
    turn.answer = "Впускные 0,30–0,40 мм"
    turn.citations(1, 1)
    spans.end("chat-1")
    turn.finish("completed", {"model_calls": 2})

    (root,) = _spans("ход чата")
    calls = sorted(_spans("вызов модели"), key=lambda span: span.start_time or 0)
    (tool,) = _spans("search_manual")
    (judge,) = _spans("судья поиска")
    assert len(calls) == 2
    assert root.attributes is not None and calls[0].attributes is not None and calls[1].attributes is not None
    # Все шаги — в одном трейсе под ходом, шаг судьи — под инструментом.
    assert {span.context.trace_id for span in EXPORTER.get_finished_spans()} == {root.context.trace_id}
    assert all(span.parent is not None and span.parent.span_id == root.context.span_id for span in [*calls, tool])
    assert judge.parent is not None and judge.parent.span_id == tool.context.span_id
    # Токены: prompt — весь ввод, кэш — его часть.
    assert calls[0].attributes[SpanAttributes.LLM_TOKEN_COUNT_PROMPT] == 10000
    assert calls[0].attributes[SpanAttributes.LLM_TOKEN_COUNT_PROMPT_DETAILS_CACHE_READ] == 9000
    assert calls[0].attributes[SpanAttributes.LLM_TOKEN_COUNT_COMPLETION] == 200
    # Вход вызова — то, что пришло модели с её прошлого ответа.
    assert calls[0].attributes[SpanAttributes.INPUT_VALUE] == "какие зазоры на клапанах?"
    assert calls[1].attributes[SpanAttributes.INPUT_VALUE] == "впуск 0,30-0,40 мм"
    assert "search_manual" in str(calls[0].attributes[SpanAttributes.OUTPUT_VALUE])
    assert root.attributes[SpanAttributes.SESSION_ID] == "chat-1"
    assert root.attributes[SpanAttributes.OUTPUT_VALUE] == "Впускные 0,30–0,40 мм"
    assert root.status.status_code != StatusCode.ERROR


def test_tool_error_marks_step_and_turn_outcome() -> None:
    spans = TurnSpans()
    turn = TurnTrace("chat-2", "составь заявку", "deepseek-flash", {})
    spans.begin("chat-2", turn.span)
    with pytest.raises(ToolError):
        with spans.tool("chat-2", "draft_ticket", {}):
            raise ToolError("Заявку не оформляем: норма")
    spans.end("chat-2")
    turn.finish("timeout", {})

    (tool,) = _spans("draft_ticket")
    (root,) = _spans("ход чата")
    assert tool.status.status_code == StatusCode.ERROR
    assert root.status.status_code == StatusCode.ERROR


def test_tool_outside_turn_starts_own_trace() -> None:
    with TurnSpans().tool("chat-3", "get_diagnosis", {}):
        pass
    (tool,) = _spans("get_diagnosis")
    assert tool.parent is None


def test_session_event_only_for_this_chat() -> None:
    from deepseek_harness.models import Notification

    event = {"type": "tool/call", "data": {"name": "x"}}
    mine = Notification(method="session.event", payload={"sessionId": "chat-4", "event": event})
    other = Notification(method="session.event", payload={"sessionId": "chat-5", "event": event})
    assert _session_event("chat-4", mine) == ("tool/call", {"name": "x"})
    assert _session_event("chat-4", other) is None


def test_json_log_carries_trace_id_inside_span() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord("mechanic", logging.INFO, __file__, 1, "ход чата %s", ("chat-6",), None)
    outside = json.loads(formatter.format(record))
    with tracer.start_as_current_span("шаг") as span:
        inside = json.loads(formatter.format(record))
    assert outside["message"] == "ход чата chat-6" and "trace_id" not in outside
    assert inside["trace_id"] == format(span.get_span_context().trace_id, "032x")
