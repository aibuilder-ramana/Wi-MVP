"""One trusted action scope, shared by all the provider adapters."""
import os
import threading
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterator
from uuid import UUID, uuid4

HEADER = "X-Wi-Request-Id"
PER_USD = 100


def setting(name: str, default: int) -> Decimal:
    value = Decimal(os.getenv(f"CREDITS_{name}", str(default)))
    if not value.is_finite() or value <= 0 or value != value.quantize(Decimal("0.00000001")):
        raise ValueError(f"Invalid CREDITS_{name}")
    return value


def mode() -> str:
    value = os.getenv("CREDITS_MODE", "off")
    if value not in {"off", "shadow", "on"}:
        raise ValueError("CREDITS_MODE must be off, shadow or on")
    return value


def _ids(name: str) -> frozenset[str]:
    return frozenset(part.strip().lower() for part in os.getenv(name, "").split(",") if part.strip())


def preview_users() -> frozenset[str]:
    """Who sees shadow mode's estimates: CREDITS_PREVIEW_USER_ID, one account id or
    several separated by commas (owner, 2026-12-31: the owner and Gourav)."""
    return _ids("CREDITS_PREVIEW_USER_ID")


def enforced_users() -> frozenset[str]:
    """Accounts on the real thing while the rest of Wi is in shadow: CREDITS_ON_USER_IDS,
    comma separated (owner, 2027-01-01: a live test on the owner's own account). They are
    charged, stopped at the task limit and refused at 0, exactly as in on mode."""
    return _ids("CREDITS_ON_USER_IDS")


def mode_for(user_id: UUID | None) -> str:
    """One account's mode: "on" for an enforced account while Wi is in shadow, else Wi's mode."""
    current = mode()
    if current == "shadow" and user_id is not None and str(user_id).lower() in enforced_users():
        return "on"
    return current


def visible(user_id: UUID) -> bool:
    current = mode_for(user_id)
    return current == "on" or (current == "shadow" and str(user_id) in preview_users())


@dataclass
class CreditRequest:
    payer: UUID
    channel: str
    request_id: UUID
    # Mutated by worker threads too. Once blocked, even a caught provider
    # exception (e.g. an optional tool) must never become a billable answer.
    blocked: bool = False
    quote: Decimal | None = None
    spent: Decimal = Decimal(0)
    refusal: str = ""
    feature: str = ""
    limit_logged: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @classmethod
    def new(cls, user_id: UUID, channel: str) -> "CreditRequest":
        return cls(user_id, channel, uuid4())


_scope: ContextVar[CreditRequest | None] = ContextVar("wi_credit_request", default=None)


def current() -> CreditRequest | None:
    return _scope.get()


@contextmanager
def charged_to(request: CreditRequest | None) -> Iterator[None]:
    token = _scope.set(request)
    try:
        yield
    finally:
        _scope.reset(token)


def platform_paid() -> AbstractContextManager[None]:
    return charged_to(None)
