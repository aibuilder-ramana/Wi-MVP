"""Wallet writes are serialized on one user. Provider calls never touch a wallet."""
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway import budget
from llm_gateway.credits import PER_USD, CreditRequest, charged_to, mode, mode_for, setting, visible
from wi_common.db.models import CreditTransaction as Tx
from wi_common.db.models import CreditWallet, Expert, User, UserStatus
from wi_common.db.session import db_manager

logger = logging.getLogger(__name__)
ZERO = Decimal(0)
CENT = Decimal("0.01")
UNAVAILABLE = {"code": "credits_unavailable", "message": "Wi can't answer right now. Please try again in a moment."}


class DuplicateRequest(Exception):
    """Transport redelivery of an already settled request."""


class CreditError(Exception):
    def __init__(self, *, empty: bool = False, refusal: str = ""):
        contact = os.getenv("CREDITS_SUPPORT_CONTACT") or "ramana@askwi.ai"
        self.status = 402 if empty else 503
        self.detail = {
            "code": "credits_exhausted",
            "message": "You've used all your Wi Credits. Buying credits is coming soon. "
                       f"To get more now, contact us at {contact}.",
        } if empty else UNAVAILABLE
        if refusal:
            self.status = 429
            self.detail = {"code": refusal, "message": budget.refusal_message(refusal)}
        super().__init__(self.detail["message"])


def display(value: Decimal) -> str:
    rounded = value.quantize(CENT, rounding=ROUND_HALF_UP)
    if value and not rounded:
        return "<0.01" if value > 0 else "-<0.01"
    return f"{rounded:.2f}"


def eligible(user: User) -> bool:
    return user.status == UserStatus.ACTIVE and not (user.preferences or {}).get("guest")


async def grant(session: AsyncSession, user_id: UUID, *, expert: bool = False, admin: bool = False) -> None:
    """Registration hook. Called after identity verification in the caller's transaction."""
    if admin:
        await _grant(session, user_id, expert)
        return
    if mode() == "off":
        return
    # In every mode, a missing migration or ledger outage must never block registration:
    # wallet() repairs a missing grant on the user's first message.
    await session.flush()
    try:
        async with session.begin_nested():
            await _grant(session, user_id, expert)
    except Exception:
        logger.warning("Grant deferred until next wallet read", exc_info=True)


async def _grant(session: AsyncSession, user_id: UUID, expert: bool) -> None:
    await session.flush()
    await session.execute(insert(CreditWallet).values(user_id=user_id).on_conflict_do_nothing())
    welcome = setting("WELCOME", 200)
    grants = [("welcome", welcome)]
    if expert:
        original = await session.scalar(select(Tx.credits).where(
            Tx.user_id == user_id, Tx.kind == "grant", Tx.activity == "welcome"))
        grants.append(("expert_welcome", setting("EXPERT_TOTAL", 500) - (original or welcome)))
    for activity, value in grants:
        if value > 0:
            added = await session.scalar(insert(Tx).values(
                user_id=user_id, kind="grant", activity=activity, credits=value,
            ).on_conflict_do_nothing().returning(Tx.id))
            if added:
                await session.execute(update(CreditWallet).where(CreditWallet.user_id == user_id).values(
                    balance=CreditWallet.balance + value, welcome_pending=CreditWallet.welcome_pending + value,
                ))


async def wallet(session: AsyncSession, user_id: UUID, *, admin: bool = False) -> CreditWallet:
    # A user may have registered or become an expert while the feature was
    # off, after the migration. Repair either missing grant on first use.
    registered = select(Expert.id).where(
        Expert.user_id == user_id, Expert.is_dummy.is_(False),
        Expert.lifecycle.in_(("registered", "silver", "gold")),
    ).exists()
    grants = select(Tx.id).where(Tx.user_id == user_id, Tx.kind == "grant")
    row = (await session.execute(
        select(CreditWallet, registered, grants.where(Tx.activity == "welcome").exists(),
               grants.where(Tx.activity == "expert_welcome").exists())
        .select_from(User).outerjoin(CreditWallet, CreditWallet.user_id == User.id)
        .where(User.id == user_id, User.status == UserStatus.ACTIVE,
               ~User.preferences.contains({"guest": True}))
    )).one_or_none()
    if row is None:
        raise CreditError()
    found: CreditWallet | None
    found, expert, welcome, bonus = row
    if not welcome or (expert and not bonus):
        await grant(session, user_id, expert=expert, admin=admin)
        found = await session.get(CreditWallet, user_id, populate_existing=True)
    if found is None:
        raise CreditError()
    return found


async def start(user_id: UUID, channel: str, *, key: UUID | None = None) -> CreditRequest | None:
    if mode() == "off":
        return None
    request = CreditRequest(user_id, channel, key) if key else CreditRequest.new(user_id, channel)
    try:
        async with db_manager.session() as session:
            if key and await session.scalar(select(Tx.id).where(Tx.request_id == key, Tx.kind == "charge")):
                raise DuplicateRequest()
            account = await wallet(session, user_id)
            if mode_for(user_id) == "on" and account.balance <= 0:
                raise CreditError(empty=True)
    except DuplicateRequest:
        raise
    except Exception as exc:
        if mode_for(user_id) == "shadow":
            logger.warning("Shadow wallet unavailable", extra={"request_id": str(request.request_id)})
            return None
        if isinstance(exc, CreditError):
            raise
        logger.exception("Credit check unavailable")
        raise CreditError() from exc
    return request


def split(total: Decimal, research: Decimal, billed: Decimal) -> dict[str, Decimal]:
    """Prorate the final partial answer, preserving the exact wallet debit."""
    web = (research * billed / total).quantize(Decimal("0.00000001")) if total else ZERO
    return {"ai": billed - web, "web_research": web}


def receipt(billed: Decimal, left: Decimal, amounts: dict[str, Decimal]) -> dict[str, Any]:
    # Give the display remainder to the larger line so the two always add up.
    small = min(amounts, key=lambda k: amounts[k])
    rounded = amounts[small].quantize(CENT, rounding=ROUND_HALF_UP)
    parts = [{"key": k, "credits": display(rounded if k == small else billed.quantize(CENT, rounding=ROUND_HALF_UP) - rounded)}
             for k, v in amounts.items() if v]
    if billed and billed.quantize(CENT, rounding=ROUND_HALF_UP) == 0:
        parts = [{"key": max(amounts, key=lambda k: amounts[k]), "credits": display(billed)}]
    return {"used": display(billed), "left": display(left), "low": left < setting("LOW", 20), "breakdown": parts}


def line(data: dict[str, Any]) -> str:
    suffix = " · Running low" if data["low"] else ""
    label = "estimated" if data.get("preview") else "used"
    return f"◈ {data['used']} credits {label} · {data['left']} left{suffix}"


def free_receipt(req: CreditRequest, balance: Decimal) -> dict[str, Any] | None:
    return receipt(ZERO, balance, split(ZERO, ZERO, ZERO)) if visible(req.payer) else None


async def charge(session: AsyncSession, req: CreditRequest, *, preview: bool = False) -> dict[str, Any] | None:
    """Lock, measure and post once. A retry returns the original receipt."""
    if req.blocked:
        return None
    query = select(CreditWallet).where(CreditWallet.user_id == req.payer).execution_options(populate_existing=True)
    account = await session.scalar(query if preview else query.with_for_update())
    if not account:
        raise CreditError()
    rows = await session.execute(select(Tx.activity, func.sum(Tx.cost_usd)).where(
        Tx.user_id == req.payer, Tx.request_id == req.request_id, Tx.kind == "call").group_by(Tx.activity))
    costs = {activity: (cost or ZERO) * PER_USD for activity, cost in rows}
    if not costs:
        return free_receipt(req, account.balance)
    total = sum(costs.values(), ZERO)
    previous = await session.scalar(select(Tx).where(Tx.kind == "charge", Tx.request_id == req.request_id))
    if previous is not None:
        if previous.user_id != req.payer:
            raise CreditError()
        billed, left = -previous.credits, previous.balance_after
    else:
        billed = min(total, account.balance, setting("REQUEST_CAP", 25)) if mode_for(req.payer) == "on" else ZERO
        billed = min(billed, req.quote if req.quote is not None else billed)
        left = account.balance - billed
        if preview:
            req.quote = billed
        else:
            account.balance = left
    if previous is None and not preview:
        session.add(Tx(user_id=req.payer, request_id=req.request_id, kind="charge", channel=req.channel,
                       credits=-billed, balance_after=left, cost_usd=total / PER_USD,
                       activity="shadow" if mode_for(req.payer) == "shadow" else "answer"))
        await session.flush()
    if not visible(req.payer) or left is None:
        return None
    shown = total if mode_for(req.payer) == "shadow" else billed
    data = receipt(shown, left, split(total, costs.get("web_research", ZERO), shown))
    if mode_for(req.payer) == "shadow":
        data["preview"] = True
    return data


async def save_charge(session: AsyncSession, req: CreditRequest) -> dict[str, Any] | None:
    await session.flush()
    try:
        async with session.begin_nested():
            return await charge(session, req)
    except Exception:
        logger.exception("Settlement failed, preserving work", extra={"request_id": str(req.request_id)})
        return None


async def finish(req: CreditRequest | None) -> dict[str, Any] | None:
    """A completed answer must remain available even if accounting fails."""
    if req is None or req.blocked:
        return None
    try:
        async with db_manager.session() as session:
            return await charge(session, req)
    except Exception:
        logger.exception("Could not settle completed request", extra={"request_id": str(req.request_id)})
        return None


@asynccontextmanager
async def action(user_id: UUID) -> AsyncIterator[None]:
    """For synchronous expert actions that return only after their work is saved."""
    req = await start(user_id, "expert")
    try:
        with charged_to(req):
            yield
    except Exception as exc:
        if req and req.refusal:
            raise CreditError(refusal=req.refusal) from exc
        raise
    check_refusal(req)
    await finish(req)


def check_refusal(req: CreditRequest | None) -> None:
    if req and req.refusal:
        raise CreditError(refusal=req.refusal)


def validate_top_up(amount: Decimal, reference: str, note: str) -> None:
    if (not amount.is_finite() or not ZERO < amount < 10**10 or amount != amount.quantize(Decimal("0.00000001"))
            or not 1 <= len(reference.strip()) <= 255 or not 1 <= len(note.strip()) <= 255):
        raise ValueError("Invalid top-up amount, reference or reason")


async def top_up(session: AsyncSession, user_id: UUID, amount: Decimal, reference: str, note: str) -> Decimal:
    validate_top_up(amount, reference, note)
    account = await session.scalar(select(CreditWallet).where(CreditWallet.user_id == user_id)
                                   .with_for_update().execution_options(populate_existing=True))
    if account is None:
        raise ValueError("No wallet for this account")
    added = await session.scalar(insert(Tx).values(
        user_id=user_id, kind="topup", credits=amount, reference=reference, note=note,
        balance_after=account.balance + amount,
    ).on_conflict_do_nothing().returning(Tx.id))
    if added:
        account.balance += amount
        await session.flush()
    else:
        old = await session.scalar(select(Tx).where(Tx.kind == "topup", Tx.reference == reference))
        if not old or (old.user_id, old.credits, old.note) != (user_id, amount, note):
            raise ValueError("This top-up reference is already in use")
    return account.balance


async def merge_credit(session: AsyncSession, source: UUID, target: UUID) -> None:
    """The source user is deleted after this merge. Never transfer a second gift."""
    wallets = list(await session.scalars(select(CreditWallet).where(
        CreditWallet.user_id.in_([source, target])).order_by(CreditWallet.user_id).with_for_update()))
    old = next((w for w in wallets if w.user_id == source), None)
    if not old:
        return
    funds = await session.scalar(select(func.sum(Tx.credits)).where(
        Tx.user_id == source, Tx.kind.in_(("topup", "purchase"))))
    amount = min(old.balance, funds or ZERO)
    if amount:
        if len(wallets) == 1:
            await session.execute(insert(CreditWallet).values(user_id=target).on_conflict_do_nothing())
        await top_up(session, target, amount, f"merge-{source}", "merged account")


async def take_welcome(session: AsyncSession, user_id: UUID, *, preview: bool = False) -> str | None:
    query = select(CreditWallet).where(CreditWallet.user_id == user_id).execution_options(populate_existing=True)
    account = await session.scalar(query if preview else query.with_for_update())
    if not account or not account.welcome_pending:
        return None
    value = account.welcome_pending
    if not preview:
        account.welcome_pending = ZERO
    amount = f"{value:f}".rstrip("0").rstrip(".") if value.as_tuple().exponent else str(value)
    if value == setting("EXPERT_TOTAL", 500) - setting("WELCOME", 200):
        return f"🎁 {amount} more Wi Credits for becoming an expert."
    return f"🎁 {amount} complimentary Wi Credits. A welcome gift from Wi. Use them at your own pace."


async def history(user_id: UUID, positions: dict[str, int]) -> dict[int, dict[str, Any]]:
    """Rebuild receipts only for the final bubble of each persisted task."""
    if not positions or not visible(user_id):
        return {}
    try:
        async with db_manager.session() as session:
            rows = list(await session.scalars(select(Tx).where(
                Tx.user_id == user_id, Tx.channel == "web",
                Tx.request_id.in_([UUID(key) for key in positions]))))
        web: dict[str, Decimal] = {}
        for row in rows:
            if row.kind == "call" and row.activity == "web_research":
                key = str(row.request_id)
                web[key] = web.get(key, ZERO) + (row.cost_usd or ZERO)
        result = {}
        for row in rows:
            if row.kind != "charge" or row.activity != "answer" or row.balance_after is None:
                continue
            key = str(row.request_id)
            parts = split(row.cost_usd or ZERO, web.get(key, ZERO), -row.credits)
            result[positions[key]] = receipt(-row.credits, row.balance_after, parts)
        return result
    except Exception:
        logger.warning("Credit history unavailable", exc_info=True)
        return {}
