"""One structured-logging setup shared by all five services.

Before this, each service either called logging.basicConfig(level=INFO)
with the default plain-text formatter (wi_connectors, wi_super_root) or set
up nothing at all (wi_web_service, llm_gateway) - so the only way to find
out something broke in production was `railway logs` and manual grepping
(that's how the users.whatsapp_number crash in wi_super_root was found).
JSON lines make every log line filterable by service/level/logger in
Railway's own log search, and every log call can now attach structured
context (user_id, phone_number, connector, ...) via `extra={...}` instead
of interpolating it into the message string.

Every line is passed through wi_common.utils.pii before it is written:
email addresses and phone numbers are masked, in the message, in extra
fields and in tracebacks. Retention of the log stream itself is set on
the hosting platform (see docs/security/DATA_RETENTION.md).
"""
import json
import logging
import sys
import traceback
from datetime import datetime, timezone

from wi_common.utils.pii import mask_fields

_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()) | {
    "message", "asctime",
}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str):
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "service": self.service,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = {k: v for k, v in record.__dict__.items() if k not in _RESERVED}
        if extra:
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = "".join(traceback.format_exception(*record.exc_info))
        # No email addresses or phone numbers in logs (wi_common.utils.pii).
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
    # own log lines aren't buried - override per-logger with logging.getLogger(...).setLevel(...)
    # after configure_logging() if a specific one needs more detail.
    for noisy in ("httpx", "httpcore", "neo4j.notifications"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # uvicorn installs its own handlers (plain text, unmasked access lines
    # that include request paths). Route them through this formatter too.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server_logger = logging.getLogger(name)
        server_logger.handlers.clear()
        server_logger.propagate = True
