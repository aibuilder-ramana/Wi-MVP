"""One structured-logging setup shared by all five services (wi_common
re-exports it as wi_common.utils.logging).

JSON lines on stdout, filterable by service, level and logger, with
structured context passed via `extra={...}`. Inside a request or other
traced work, each line carries trace_id and span_id, so one search in
Grafana finds every line a request produced, across services.

Every line is passed through llm_gateway.pii before it is written: email
addresses and phone numbers are masked, in the message, in extra fields
and in tracebacks. Retention of the log stream itself is set on the
hosting platform and in Loki (see docs/security/DATA_RETENTION.md).
"""
import json
import logging
import sys
import traceback
from datetime import UTC, datetime

from llm_gateway.pii import mask_fields
from llm_gateway.telemetry import current_span_ids

_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()) | {
    "message", "asctime",
}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": record.getMessage(),
        }
        payload.update(current_span_ids())
        extra = {k: v for k, v in record.__dict__.items() if k not in _RESERVED}
        if extra:
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(mask_fields(payload), default=str)


def configure_logging(service: str, level: int = logging.INFO) -> None:
    """Call once at process startup, before any other logging happens.
    Idempotent - safe to call again (e.g. in tests) without doubling output.
    """
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root.addHandler(handler)

    # Quiet the noisiest third-party loggers down to WARNING so a service's
    # own log lines aren't buried.
    for noisy in ("httpx", "httpcore", "neo4j.notifications"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # uvicorn installs its own handlers (plain text, unmasked access lines
    # that include request paths). Route them through this formatter too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server_logger = logging.getLogger(name)
        server_logger.handlers.clear()
        server_logger.propagate = True
