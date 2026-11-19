"""Same structured JSON logging as wi_common.utils.logging, duplicated
rather than imported - llm_gateway is the lowest-level service (everything
else depends on it, not the other way around), so it can't take a
wi_common dependency without inverting that direction. Keep the two in
sync if the format ever changes.
"""
import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime, timezone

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
        extra = {k: v for k, v in record.__dict__.items() if k not in _RESERVED}
        if extra:
            payload.update(extra)
        if record.exc_info:
            payload["exception"] = "".join(traceback.format_exception(*record.exc_info))
        return json.dumps(_mask(payload), default=str)


_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
_PHONE = re.compile(r"(?:(?<![\w/])\+|%2[Bb])\d[\d \-]{6,16}(\d{4})\b")


def _mask(payload: dict[str, object]) -> dict[str, object]:
    """Same masking as wi_common.utils.pii (this package can't import it):
    no email addresses or phone numbers in logs, never prompt text."""
    out: dict[str, object] = {}
    for key, value in payload.items():
        if isinstance(value, str):
            value = _EMAIL.sub(lambda m: f"***@{m.group(1)}", value)
            value = _PHONE.sub(lambda m: f"+********{m.group(1)}", value)
        out[key] = value
    return out


def configure_logging(service: str, level: int = logging.INFO) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root.addHandler(handler)

    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
