"""The current trace and span ids, for log lines and response headers."""
from opentelemetry import trace


def current_trace_id() -> str | None:
    """32 hex characters, or None outside any span."""
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


def current_span_ids() -> dict[str, str]:
    """{"trace_id": ..., "span_id": ...} inside a span, else {}."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return {}
    return {"trace_id": format(context.trace_id, "032x"), "span_id": format(context.span_id, "016x")}
