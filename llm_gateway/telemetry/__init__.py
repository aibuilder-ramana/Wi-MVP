"""Traces, metrics and logs over OpenTelemetry (OTLP), for every service.

Lives in llm_gateway, the lowest-level package, so the gateway itself can
use it; wi_common.telemetry re-exports it. Each service calls, at startup:

    configure_logging("<service>")
    init_telemetry("<service>")
    instrument_app(app)          # FastAPI services only

Export is off until OTEL_EXPORTER_OTLP_ENDPOINT is set. Everything that
leaves the process is scrubbed first (_redaction.py). Instruments for
application metrics come from get_meter(); they are no-ops until export
is on, so call sites never need to check.
"""
from opentelemetry.metrics import Meter
from opentelemetry.metrics import get_meter as _get_meter
from opentelemetry.trace import Tracer
from opentelemetry.trace import get_tracer as _get_tracer

from ._context import current_span_ids, current_trace_id
from ._fastapi import REQUEST_ID_HEADER, instrument_app
from ._setup import export_enabled, init_telemetry, shutdown_telemetry


def get_meter(name: str) -> Meter:
    return _get_meter(name)


def get_tracer(name: str) -> Tracer:
    return _get_tracer(name)


__all__ = [
    "REQUEST_ID_HEADER",
    "current_span_ids",
    "current_trace_id",
    "export_enabled",
    "get_meter",
    "get_tracer",
    "init_telemetry",
    "instrument_app",
    "shutdown_telemetry",
]
