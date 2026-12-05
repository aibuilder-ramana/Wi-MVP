"""In-memory metrics and spans for tests.

OpenTelemetry allows one global provider per process, so the first call
installs SDK providers backed by in-memory readers and every later call
reuses them. Instruments created at import time (before this runs) are
proxies that switch over to these providers, so module-level counters work.
"""
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, NumberDataPoint
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

_state: dict[str, Any] = {}


def _reader() -> InMemoryMetricReader:
    if "reader" not in _state:
        created = InMemoryMetricReader()
        metrics.set_meter_provider(MeterProvider(metric_readers=[created]))
        _state["reader"] = created
    reader: InMemoryMetricReader = _state["reader"]
    return reader


def metric_points(name: str) -> list[tuple[dict[str, Any], float]]:
    """(attributes, value) for every data point of the named metric. Sums
    and gauges give their value; histograms give their count."""
    data = _reader().get_metrics_data()
    points: list[tuple[dict[str, Any], float]] = []
    for resource_metrics in data.resource_metrics if data else []:
        for scope_metrics in resource_metrics.scope_metrics:
            for metric in scope_metrics.metrics:
                if metric.name != name:
                    continue
                for point in metric.data.data_points:
                    value = point.value if isinstance(point, NumberDataPoint) else point.count
                    points.append((dict(point.attributes or {}), float(value)))
    return points


def metric_value(name: str, **attributes: Any) -> float:
    """The named metric's value summed over points matching `attributes`
    (cumulative since the first call to any helper here)."""
    return sum(value for point, value in metric_points(name) if all(point.get(k) == v for k, v in attributes.items()))


def start_metrics() -> None:
    """Call before the code under test so its counters are collected."""
    _reader()


def span_exporter() -> InMemorySpanExporter:
    """An emptied in-memory exporter receiving every span from now on."""
    if "spans" not in _state:
        provider = trace.get_tracer_provider()
        if not isinstance(provider, TracerProvider):
            provider = TracerProvider()
            trace.set_tracer_provider(provider)
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        _state["spans"] = exporter
    spans: InMemorySpanExporter = _state["spans"]
    spans.clear()
    return spans


def finished_spans(name_prefix: str = "") -> list[ReadableSpan]:
    return [span for span in span_exporter_finished() if span.name.startswith(name_prefix)]


def span_exporter_finished() -> tuple[ReadableSpan, ...]:
    spans: InMemorySpanExporter | None = _state.get("spans")
    return tuple(spans.get_finished_spans()) if spans else ()
