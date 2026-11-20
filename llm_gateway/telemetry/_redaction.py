"""Keeps personal data out of everything telemetry exports.

Spans and log records are scrubbed in the process, before they leave it,
using the same rules as the JSON logs (llm_gateway.pii): email addresses
and phone numbers are masked in every string attribute, and query strings
are removed from URLs (OAuth codes, tokens and search terms live there).
The collector applies the same URL rules again as a second layer.
"""
from collections.abc import Mapping, Sequence
from typing import Any

from opentelemetry.sdk._logs import LogRecordProcessor, ReadWriteLogRecord
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from llm_gateway.pii import mask_fields

# Attributes that hold a full URL or request target: the query string is cut.
_URL_KEYS = frozenset({"http.url", "http.target", "url.full", "http.request.uri"})
# Attributes that hold only a query string: dropped.
_QUERY_KEYS = frozenset({"url.query", "http.query"})


def _strip_query(value: str) -> str:
    return value.split("?", 1)[0].split("#", 1)[0]


def _redact_value(key: str, value: Any) -> Any:
    if isinstance(value, str):
        if key in _URL_KEYS:
            value = _strip_query(value)
        return mask_fields({key: value})[key]
    if isinstance(value, Sequence) and not isinstance(value, bytes):
        return tuple(_redact_value(key, item) for item in value)
    return value


def redact_attributes(attributes: Mapping[str, Any] | None) -> dict[str, Any]:
    """A scrubbed copy: query keys dropped, URLs cut, personal data masked."""
    if not attributes:
        return {}
    return {
        key: _redact_value(key, value)
        for key, value in attributes.items()
        if key not in _QUERY_KEYS
    }


def _redact_span(span: ReadableSpan) -> ReadableSpan:
    events = [
        Event(name=event.name, attributes=redact_attributes(event.attributes), timestamp=event.timestamp)
        for event in span.events
    ]
    return ReadableSpan(
        name=_strip_query(span.name),
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=redact_attributes(span.attributes),
        events=events,
        links=span.links,
        kind=span.kind,
        status=span.status,
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class RedactingSpanExporter(SpanExporter):
    """Wraps the real exporter; every span passes through _redact_span."""

    def __init__(self, inner: SpanExporter):
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([_redact_span(span) for span in spans])

    def shutdown(self) -> None:
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._inner.force_flush(timeout_millis)


class RedactingLogRecordProcessor(LogRecordProcessor):
    """Registered before the batch exporter: log records are mutable at this
    point, so the body and attributes are masked in place."""

    def on_emit(self, log_record: ReadWriteLogRecord) -> None:
        record = log_record.log_record
        if isinstance(record.body, str):
            record.body = mask_fields({"body": record.body})["body"]
        if record.attributes:
            cleaned = redact_attributes(record.attributes)
            for key in list(record.attributes):
                if key not in cleaned:
                    del record.attributes[key]  # type: ignore[attr-defined]  # BoundedAttributes(immutable=False)
            for key, value in cleaned.items():
                record.attributes[key] = value  # type: ignore[index]  # BoundedAttributes(immutable=False)

    def shutdown(self) -> None:
        return None

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return True
