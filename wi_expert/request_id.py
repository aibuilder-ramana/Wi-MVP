"""The gate's X-Request-Id, on every log line wi-expert writes for that request,
so one id finds the request in both services (01-tecnica §1)."""
import contextvars
import logging

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar("wi_expert_request_id", default=None)

_MAX_LENGTH = 64
_ALLOWED = frozenset("0123456789abcdefABCDEF-")   # a trace id or a uuid, nothing a caller could use to forge a log line


def clean(raw: str | None) -> str | None:
    if not raw or len(raw) > _MAX_LENGTH or not set(raw) <= _ALLOWED:
        return None
    return raw


def bind(raw: str | None) -> contextvars.Token[str | None]:
    return _current.set(clean(raw))


def reset(token: contextvars.Token[str | None]) -> None:
    _current.reset(token)


def current() -> str | None:
    return _current.get()


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        request_id = _current.get()
        if request_id and not hasattr(record, "request_id"):
            record.request_id = request_id
        return True


def install_logging_filter() -> None:
    """Call after configure_logging (it replaces the root handlers)."""
    for handler in logging.getLogger().handlers:
        if not any(isinstance(existing, RequestIdFilter) for existing in handler.filters):
            handler.addFilter(RequestIdFilter())


__all__ = ["bind", "clean", "current", "install_logging_filter", "reset"]
