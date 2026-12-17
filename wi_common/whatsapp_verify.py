"""Verifying a WhatsApp number by a message the person sends (expert
sign-up, owner 2026-12-16; the design canvas's "Verify on WhatsApp").

    start()    the website: a row with a short ref ("7K4M-2QXD") and the
               number typed; the starting browser keeps a secret cookie
               (only its hash is stored). WhatsApp opens with
               prefilled_text(ref) - "Hi Wi! Ref 7K4M-2QXD" - to send.
    receive()  wi-super-root's webhook, when that message arrives: the
               number it came from is recorded - "verified" when it is the
               one typed, "mismatch" when it isn't - plus a one-time resume
               token sent back on WhatsApp (only its hash is stored).
    for_browser() / for_resume()  the website reads the row back by the
               cookie, or by the resume link opened on the phone, and signs
               that browser in (wi_web_service/api/whatsapp_verify.py);
               spend_browser() / spend_resume() make each work once.

Rows live VERIFY_MINUTES; expired ones are purged on every start().
"""
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import WhatsAppVerification
from wi_common.utils.phone import normalize_phone_number, phone_digits

VERIFY_MINUTES = 30
# No 0/O, 1/I/L: the ref is read and sometimes typed by people.
_REF_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
REF_RE = re.compile(r"\bRef[:\s]+([2-9A-Z]{4}-[2-9A-Z]{4})\b", re.IGNORECASE)


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_secret() -> str:
    return secrets.token_urlsafe(24)


def new_ref() -> str:
    raw = "".join(secrets.choice(_REF_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def prefilled_text(ref: str) -> str:
    return f"Hi Wi! Ref {ref}"


def ref_in(text: str) -> str | None:
    match = REF_RE.search(text or "")
    return match.group(1).upper() if match else None


def masked(phone: str | None) -> str:
    digits = phone_digits(phone or "")
    return f"••• ••• {digits[-4:]}" if digits else ""


def _now() -> datetime:
    return datetime.now(UTC)


async def start(session: AsyncSession, raw_phone: str, browser_secret: str, purpose: str = "expert",
                replaces: str | None = None) -> WhatsAppVerification:
    """A new verification for this browser (raises ValueError for a number
    that can't be one). `replaces`: the browser's earlier secret - its
    verification goes, so only the newest ref counts."""
    phone = normalize_phone_number(raw_phone)
    now = _now()
    await session.execute(delete(WhatsAppVerification).where(WhatsAppVerification.expires_at < now))
    if replaces:
        await session.execute(delete(WhatsAppVerification).where(WhatsAppVerification.browser_hash == digest(replaces)))
    for _ in range(5):
        ref = new_ref()
        if (await session.execute(select(WhatsAppVerification.id).where(WhatsAppVerification.ref == ref))).first() is None:
            break
    else:
        raise RuntimeError("could not pick a unique ref")
    row = WhatsAppVerification(ref=ref, purpose=purpose, phone_number=phone, browser_hash=digest(browser_secret),
                               status="pending", expires_at=now + timedelta(minutes=VERIFY_MINUTES))
    session.add(row)
    await session.flush()
    return row


@dataclass(frozen=True)
class Received:
    outcome: str                     # "verified", "mismatch" or "unknown" (no such live ref)
    resume_token: str | None = None  # only for "verified": the link sent back on WhatsApp
    purpose: str = ""


async def receive(session: AsyncSession, ref: str, from_number: str) -> Received:
    """The message with `ref` came from `from_number`. The caller commits."""
    row = (await session.execute(
        select(WhatsAppVerification).where(WhatsAppVerification.ref == ref.upper(),
                                           WhatsAppVerification.expires_at > _now())
        .with_for_update()
    )).scalar_one_or_none()
    if row is None:
        return Received("unknown")
    sender = normalize_phone_number(from_number)
    row.from_number = sender
    row.verified_at = _now()
    if phone_digits(sender) != phone_digits(row.phone_number):
        row.status = "mismatch"
        return Received("mismatch", purpose=row.purpose)
    row.status = "verified"
    token = new_secret()
    row.resume_hash = digest(token)
    return Received("verified", token, row.purpose)


async def for_browser(session: AsyncSession, browser_secret: str | None) -> WhatsAppVerification | None:
    if not browser_secret:
        return None
    return (await session.execute(
        select(WhatsAppVerification).where(WhatsAppVerification.browser_hash == digest(browser_secret),
                                           WhatsAppVerification.expires_at > _now())
    )).scalar_one_or_none()


async def for_resume(session: AsyncSession, token: str | None) -> WhatsAppVerification | None:
    if not token:
        return None
    return (await session.execute(
        select(WhatsAppVerification).where(WhatsAppVerification.resume_hash == digest(token),
                                           WhatsAppVerification.status == "verified",
                                           WhatsAppVerification.expires_at > _now())
    )).scalar_one_or_none()


def spend_browser(row: WhatsAppVerification) -> None:
    """The starting browser has signed in: its cookie can't sign in again.
    The resume link sent on WhatsApp still works once (the phone's browser)."""
    row.browser_hash = digest(new_secret())


def spend_resume(row: WhatsAppVerification) -> None:
    """The resume link has signed a browser in: it can't again."""
    row.resume_hash = None
