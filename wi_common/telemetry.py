"""Re-export: the implementation is llm_gateway.telemetry (the lowest
layer, so llm-gateway can use it too)."""
from llm_gateway.telemetry import (
    REQUEST_ID_HEADER,
    current_span_ids,
    current_trace_id,
    export_enabled,
    get_meter,
    get_tracer,
    init_telemetry,
    instrument_app,
    shutdown_telemetry,
)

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
