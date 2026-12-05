"""Short-lived sign-in state for wi_web_service (wi_web_service.auth.store).

None of these tables holds a phone number, a code or a token in the clear:
each key is an HMAC (keyed with SESSION_OTP_SECRET_KEY), so a database
dump can't be turned back into a phone number or a working credential.
Every row expires within an hour or so and is purged as rows are written.

- AuthLoginCode: the one live WhatsApp login code per phone (CASA 1.3.x).
  Random, stored hashed, deleted the first time it's used, and after
  MAX_CODE_ATTEMPTS wrong guesses.
- AuthUsedToken: one-time link tokens (the WhatsApp "connect" links)
  already used, so each works once (CASA 1.3.2).
- AuthRateLimit: fixed-window counters (OTP sends and verifies per phone,
  public requests per IP), shared by every replica and kept across
  redeploys (CASA 1.1.1).
"""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class AuthLoginCode(Base):
    __tablename__ = "auth_login_codes"

    phone_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AuthUsedToken(Base):
    __tablename__ = "auth_used_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class AuthRateLimit(Base):
    __tablename__ = "auth_rate_limits"

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    resets_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
