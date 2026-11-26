"""OpenTelemetry setup shared by every service: traces, metrics and logs.

Export is off until OTEL_EXPORTER_OTLP_ENDPOINT is set (the collector's
private address in production). Without it, a tracer provider still runs
with no exporter, so every request and log line gets a trace id that can
be searched for; nothing leaves the process.

Standard OpenTelemetry environment variables apply on top: for example
OTEL_EXPORTER_OTLP_HEADERS (the collector's auth token),
OTEL_TRACES_SAMPLER / OTEL_TRACES_SAMPLER_ARG (sampling) and
OTEL_METRIC_EXPORT_INTERVAL.
"""
import importlib
import importlib.util
import logging
import os
from collections.abc import Iterable
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor, LogRecordExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricExporter, MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

from llm_gateway.build_info import build_commit

from ._redaction import RedactingLogRecordProcessor, RedactingSpanExporter
from ._secrets import record_secret_audit

logger = logging.getLogger("llm_gateway.telemetry")

_state: dict[str, Any] = {}


def _heartbeat(_options: CallbackOptions) -> Iterable[Observation]:
    yield Observation(1)


def register_heartbeat() -> None:
    """wi.process.up = 1 on every export, from startup. A service that has
    done nothing yet (no requests, no reminders due) still reports, so
    "a service stopped reporting" means it stopped, not that it was idle."""
    metrics.get_meter("wi.process").create_observable_gauge(
        "wi.process.up", callbacks=[_heartbeat], unit="1", description="1 while the process is running",
    )


def export_enabled() -> bool:
    return bool(os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip())


def build_resource(service: str) -> Resource:
    return Resource.create({
        "service.name": service,
        "service.namespace": "wi",
        "service.version": build_commit(),
        "deployment.environment.name": os.environ.get("APP_ENV", "development"),
    })


def build_tracer_provider(resource: Resource, exporter: SpanExporter | None) -> TracerProvider:
    provider = TracerProvider(resource=resource)
    if exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(RedactingSpanExporter(exporter)))
    return provider


def build_meter_provider(resource: Resource, reader: MetricReader | None) -> MeterProvider:
    return MeterProvider(resource=resource, metric_readers=[reader] if reader else [])


def build_logger_provider(resource: Resource, exporter: LogRecordExporter) -> LoggerProvider:
    provider = LoggerProvider(resource=resource)
    # Order matters: the redactor sees each record before the batcher queues it.
    provider.add_log_record_processor(RedactingLogRecordProcessor())
    provider.add_log_record_processor(BatchLogRecordProcessor(exporter))
    return provider


class _NotOpenTelemetry(logging.Filter):
    """The SDK's own warnings (an export that failed, say) are not shipped
    back through the exporter that produced them."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not record.name.startswith("opentelemetry")


def _otlp_exporters() -> tuple[SpanExporter, MetricExporter, LogRecordExporter]:
    from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return OTLPSpanExporter(), OTLPMetricExporter(), OTLPLogExporter()


def _instrument_libraries() -> None:
    """Client libraries the services share, each instrumented only where it
    is installed. They record timing and status only: no request or
    response bodies, no SQL parameter values, no Kafka message values."""
    from opentelemetry.instrumentation.instrumentor import BaseInstrumentor  # type: ignore[attr-defined]  # untyped module

    candidates: list[tuple[str, str, str]] = [
        ("httpx", "opentelemetry.instrumentation.httpx", "HTTPXClientInstrumentor"),
        ("asyncpg", "opentelemetry.instrumentation.asyncpg", "AsyncPGInstrumentor"),
        ("aiokafka", "opentelemetry.instrumentation.aiokafka", "AIOKafkaInstrumentor"),
    ]
    for library, module_name, class_name in candidates:
        if importlib.util.find_spec(library) is None:
            continue
        instrumentor: BaseInstrumentor = getattr(importlib.import_module(module_name), class_name)()
        instrumentor.instrument()


def init_telemetry(service: str) -> None:
    """Call once at process startup, after configure_logging(). Idempotent."""
    if _state.get("service"):
        return
    _state["service"] = service
    # Stable HTTP semantic conventions: http.server.request.duration in
    # seconds, labelled by route template, method and status code.
    os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
    resource = build_resource(service)

    if not export_enabled():
        trace.set_tracer_provider(build_tracer_provider(resource, None))
        record_secret_audit(service)          # still logged locally
        return

    span_exporter, metric_exporter, log_exporter = _otlp_exporters()
    trace.set_tracer_provider(build_tracer_provider(resource, span_exporter))
    metrics.set_meter_provider(build_meter_provider(resource, PeriodicExportingMetricReader(metric_exporter)))
    register_heartbeat()

    logger_provider = build_logger_provider(resource, log_exporter)
    handler = LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
    handler.addFilter(_NotOpenTelemetry())
    logging.getLogger().addHandler(handler)
    _state["logger_provider"] = logger_provider
    _state["exporting"] = True

    _instrument_libraries()
    logger.info("telemetry export on", extra={"otel_service": service})
    record_secret_audit(service)              # after the log handler, so Loki gets the record


def shutdown_telemetry() -> None:
    """Flushes whatever is still queued. The SDK also does this at exit;
    workers call it explicitly so a clean stop never drops the last batch."""
    if not _state.get("exporting"):
        return
    tracer_provider = trace.get_tracer_provider()
    if isinstance(tracer_provider, TracerProvider):
        tracer_provider.shutdown()
    meter_provider = metrics.get_meter_provider()
    if isinstance(meter_provider, MeterProvider):
        meter_provider.shutdown()
    logger_provider = _state.get("logger_provider")
    if isinstance(logger_provider, LoggerProvider):
        logger_provider.shutdown()
