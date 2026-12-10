"""Where sign-in state lives: login codes, used link tokens and rate-limit
counters (models: wi_common.db.models.auth_state). Moved here from
wi_web_service/auth/store.py in S01 so the expert server can use the same
single-use state.

Postgres in production, so limits and single-use checks hold across
replicas and redeploys. Every key is an HMAC (SESSION_OTP_SECRET_KEY) of
the phone number, IP or token, never the value itself. The interface is
small so the fake-database API tests can run on MemoryStore (use()),
while PostgresStore has its own live-database tests.
"""
import hashlib
import hmac
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert

from wi_common.config import get_settings
from wi_common.db.models import AuthLoginCode, AuthRateLimit, AuthUsedToken
from wi_common.db.session import db_manager

CodeCheck = Literal["ok", "wrong", "missing"]
# A code is dropped after this many wrong guesses: the user asks for a new one.
MAX_CODE_ATTEMPTS = 5
# Writes that also purge expired rows, on average (keeps the tables tiny
# without a scheduled job).
_PURGE_EVERY = 50


def key_hash(value: str) -> str:
    secret = get_settings().session.otp_secret_key.encode("utf-8")
    return hmac.new(secret, value.encode("utf-8"), hashlib.sha256).hexdigest()


class Store(Protocol):
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool: ...
    async def save_code(self, phone: str, code: str, expires_at: datetime) -> None: ...
    async def check_code(self, phone: str, code: str, now: datetime) -> CodeCheck: ...
    async def use_token(self, token: str, expires_at: datetime) -> bool: ...


def _now() -> datetime:
    return datetime.now(UTC)


class PostgresStore:
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Counts one hit; True while the window's count is within limit."""
        now = _now()
        resets_at = now + timedelta(seconds=window_seconds)
        expired = AuthRateLimit.resets_at <= now
        statement = insert(AuthRateLimit).values(key_hash=key_hash(key), count=1, resets_at=resets_at).on_conflict_do_update(
            index_elements=[AuthRateLimit.key_hash],
            set_={
                "count": case((expired, 1), else_=AuthRateLimit.count + 1),
                "resets_at": case((expired, resets_at), else_=AuthRateLimit.resets_at),
            },
        ).returning(AuthRateLimit.count)
        async with db_manager.session() as session:
            count = (await session.execute(statement)).scalar_one()
            if random.randrange(_PURGE_EVERY) == 0:  # noqa: S311 - housekeeping, not security
                await session.execute(delete(AuthRateLimit).where(AuthRateLimit.resets_at <= now))
        return int(count) <= limit

    async def save_code(self, phone: str, code: str, expires_at: datetime) -> None:
        """The phone's one live code: a new code replaces the previous one."""
        values = {"phone_hash": key_hash(phone), "code_hash": key_hash(f"{phone}:{code}"),
                  "expires_at": expires_at, "attempts": 0}
        statement = insert(AuthLoginCode).values(**values).on_conflict_do_update(
            index_elements=[AuthLoginCode.phone_hash],
            set_={k: v for k, v in values.items() if k != "phone_hash"},
        )
        async with db_manager.session() as session:
            await session.execute(statement)
            if random.randrange(_PURGE_EVERY) == 0:  # noqa: S311 - housekeeping, not security
                await session.execute(delete(AuthLoginCode).where(AuthLoginCode.expires_at <= _now()))

    async def check_code(self, phone: str, code: str, now: datetime) -> CodeCheck:
        """"ok" (and the code is gone: single use), "wrong", or "missing"
        (none sent, expired, or used up)."""
        async with db_manager.session() as session:
            row = (await session.execute(
                select(AuthLoginCode).where(AuthLoginCode.phone_hash == key_hash(phone)).with_for_update()
            )).scalar_one_or_none()
            if row is None:
                return "missing"
            if row.expires_at <= now:
                await session.delete(row)
                return "missing"
            if hmac.compare_digest(row.code_hash, key_hash(f"{phone}:{code}")):
                await session.delete(row)
                return "ok"
            row.attempts += 1
            if row.attempts >= MAX_CODE_ATTEMPTS:
                await session.delete(row)
            return "wrong"

    async def use_token(self, token: str, expires_at: datetime) -> bool:
        """True the first time `token` is used, False ever after."""
        statement = insert(AuthUsedToken).values(token_hash=key_hash(token), expires_at=expires_at).on_conflict_do_nothing(
            index_elements=[AuthUsedToken.token_hash],
        ).returning(AuthUsedToken.token_hash)
        async with db_manager.session() as session:
            first = (await session.execute(statement)).scalar_one_or_none() is not None
            if random.randrange(_PURGE_EVERY) == 0:  # noqa: S311 - housekeeping, not security
                await session.execute(delete(AuthUsedToken).where(AuthUsedToken.expires_at <= _now()))
        return first


@dataclass
class _Code:
    code_hash: str
    expires_at: datetime
    attempts: int = 0


class MemoryStore:
    """Same behaviour, in one process: for tests and local development."""

    def __init__(self) -> None:
        self.counters: dict[str, tuple[int, datetime]] = {}
        self.codes: dict[str, _Code] = {}
        self.tokens: dict[str, datetime] = {}

    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        now = _now()
        count, resets_at = self.counters.get(key, (0, now))
        if resets_at <= now:
            count, resets_at = 0, now + timedelta(seconds=window_seconds)
        self.counters[key] = (count + 1, resets_at)
        return count + 1 <= limit

    async def save_code(self, phone: str, code: str, expires_at: datetime) -> None:
        self.codes[phone] = _Code(key_hash(f"{phone}:{code}"), expires_at)

    async def check_code(self, phone: str, code: str, now: datetime) -> CodeCheck:
        row = self.codes.get(phone)
        if row is None or row.expires_at <= now:
            self.codes.pop(phone, None)
            return "missing"
        if hmac.compare_digest(row.code_hash, key_hash(f"{phone}:{code}")):
            del self.codes[phone]
            return "ok"
        row.attempts += 1
        if row.attempts >= MAX_CODE_ATTEMPTS:
            del self.codes[phone]
        return "wrong"

    async def use_token(self, token: str, expires_at: datetime) -> bool:
        if token in self.tokens:
            return False
        self.tokens[token] = expires_at
        return True


_store: Store = PostgresStore()


def current() -> Store:
    return _store


def use(store: Store) -> Store:
    """Swaps the store (tests); returns the previous one."""
    global _store
    previous, _store = _store, store
    return previous


__all__ = [
    "CodeCheck", "MAX_CODE_ATTEMPTS", "MemoryStore", "PostgresStore", "Store", "current", "key_hash", "use",
]
