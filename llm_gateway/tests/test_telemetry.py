"""Telemetry: what leaves the process is scrubbed, ids reach logs and
responses, and nothing is exported unless an endpoint is configured."""
import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from llm_gateway import telemetry
from llm_gateway.logging_config import JsonFormatter
from llm_gateway.telemetry import _setup
from llm_gateway.telemetry._redaction import RedactingSpanExporter, redact_attributes


def _tracer_with_memory_exporter() -> tuple[trace.Tracer, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = _setup.build_tracer_provider(_setup.build_resource("test"), None)
    provider.add_span_processor(SimpleSpanProcessor(RedactingSpanExporter(exporter)))
    return provider.get_tracer("test"), exporter


def test_redact_attributes_cuts_query_strings_and_masks_personal_data() -> None:
    cleaned = redact_attributes({
        "url.full": "https://getwi.app/auth/callback?code=secret-oauth-code&state=x",
        "http.target": "/auth/callback?code=secret-oauth-code",
        "url.query": "code=secret-oauth-code",
        "user.note": "mail ramesh@example.com or call +919876543210",
        "phone_number": "+919876543210",
        "http.status_code": 200,
        "tags": ["a@example.com", "plain"],
    })
    assert cleaned["url.full"] == "https://getwi.app/auth/callback"
    assert cleaned["http.target"] == "/auth/callback"
    assert "url.query" not in cleaned
    assert "ramesh@" not in cleaned["user.note"] and "***@example.com" in cleaned["user.note"]
    assert "9876543210" not in cleaned["user.note"]
    assert "9876543210" not in cleaned["phone_number"]
    assert cleaned["http.status_code"] == 200
    assert cleaned["tags"] == ("***@example.com", "plain")


def test_exported_spans_are_redacted_including_exception_events() -> None:
    tracer, exporter = _tracer_with_memory_exporter()
    with tracer.start_as_current_span("GET /search?q=ramesh@example.com") as span:
        span.set_attribute("url.full", "https://x.test/search?q=ramesh@example.com")
        span.record_exception(ValueError("bad number +919876543210"))
    (exported,) = exporter.get_finished_spans()
    assert exported.name == "GET /search"
    assert exported.attributes is not None
    assert exported.attributes["url.full"] == "https://x.test/search"
    event_text = json.dumps(dict(exported.events[0].attributes or {}))
    assert "9876543210" not in event_text


def test_log_records_are_redacted_before_export() -> None:
    exporter = InMemoryLogRecordExporter()
    provider = _setup.build_logger_provider(_setup.build_resource("test"), exporter)
    log = logging.getLogger("test.telemetry.export")
    handler = LoggingHandler(logger_provider=provider)
    log.addHandler(handler)
    try:
        log.warning("OTP failed for %s", "+919876543210", extra={"email": "a@example.com"})
        provider.force_flush()
    finally:
        log.removeHandler(handler)
    (record,) = exporter.get_finished_logs()
    body = record.log_record.body
    attributes = dict(record.log_record.attributes or {})
    assert isinstance(body, str) and "9876543210" not in body
    assert "a@example.com" not in json.dumps(attributes)


def test_json_log_lines_carry_the_trace_id() -> None:
    tracer, _ = _tracer_with_memory_exporter()
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", (), None)
    with tracer.start_as_current_span("work") as span:
        line = json.loads(JsonFormatter("svc").format(record))
        expected = format(span.get_span_context().trace_id, "032x")
    assert line["trace_id"] == expected
    assert len(line["span_id"]) == 16
    outside = json.loads(JsonFormatter("svc").format(record))
    assert "trace_id" not in outside


def test_responses_carry_the_request_id_and_health_is_not_traced() -> None:
    exporter = InMemorySpanExporter()
    provider = _setup.build_tracer_provider(_setup.build_resource("test"), None)
    provider.add_span_processor(SimpleSpanProcessor(exporter))

    app = FastAPI()

    @app.get("/items/{item_id}")
    async def item(item_id: str) -> dict[str, str]:
        return {"trace": telemetry.current_trace_id() or ""}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    telemetry.instrument_app(app, tracer_provider=provider)

    client = TestClient(app)
    response = client.get("/items/abc")
    assert response.headers[telemetry.REQUEST_ID_HEADER] == response.json()["trace"]
    assert len(response.headers[telemetry.REQUEST_ID_HEADER]) == 32

    client.get("/health")
    server_spans = [s for s in exporter.get_finished_spans() if s.kind == trace.SpanKind.SERVER]
    assert [s.name for s in server_spans] == ["GET /items/{item_id}"]


def test_nothing_is_exported_without_an_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert not telemetry.export_enabled()

    def _fail() -> None:
        raise AssertionError("exporters must not be built without an endpoint")

    monkeypatch.setattr(_setup, "_otlp_exporters", _fail)
    monkeypatch.setattr(_setup, "_state", {})
    monkeypatch.setattr(trace, "set_tracer_provider", lambda provider: None)
    telemetry.init_telemetry("test-service")
    telemetry.shutdown_telemetry()  # a no-op while not exporting


def test_endpoint_turns_export_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector.internal:4318")
    assert telemetry.export_enabled()


def test_every_process_reports_a_heartbeat_from_startup() -> None:
    """So an idle service (no requests yet) is still seen as running."""
    from llm_gateway.telemetry import testing

    testing.start_metrics()
    _setup.register_heartbeat()
    assert testing.metric_value("wi.process.up") >= 1
