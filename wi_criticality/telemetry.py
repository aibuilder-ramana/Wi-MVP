"""Service metrics. Labels are bounded, code- or config-defined values; no
user, request or prompt ever becomes a label."""
from llm_gateway.telemetry import get_meter

_meter = get_meter("wi.criticality")

requests = _meter.create_counter(
    "wi.criticality.requests", unit="{request}", description="Classifications, by status, band and config version",
)
provider_duration = _meter.create_histogram(
    "wi.criticality.provider.duration", unit="s", description="Jev call time, by status and model",
)
input_tokens = _meter.create_counter(
    "wi.criticality.provider.input_tokens", unit="{token}", description="Input tokens billed by Jev, by model",
)
breaker_open = _meter.create_gauge(
    "wi.criticality.breaker.open", unit="1", description="1 while the circuit breaker is open",
)
