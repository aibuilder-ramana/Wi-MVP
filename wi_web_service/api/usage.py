"""Authenticated, content-free wallet summary. One row per answer."""
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from llm_gateway.credits import setting, visible
from wi_common import credits
from wi_common.credits import ZERO, display
from wi_common.db.models import CreditTransaction as Tx
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_web_service.auth.session import CurrentUser

router = APIRouter(prefix="/api/usage", tags=["usage"])
logger = logging.getLogger(__name__)
PAGE_SIZE = 20
LABELS = {"topup": "Credits added by Wi", "purchase": "Purchase", "charge": "AI answer", "grant": "Welcome gift"}


async def _breakdown(session: AsyncSession, user_id: uuid.UUID) -> list[dict[str, str]]:
    calls = aliased(Tx)
    rows = await session.execute(
        select(Tx.id, Tx.credits, func.sum(calls.cost_usd),
               func.sum(calls.cost_usd).filter(calls.activity == "web_research"))
        .join(calls, calls.request_id == Tx.request_id)
        .where(Tx.user_id == user_id, Tx.kind == "charge", Tx.credits < 0,
               Tx.created_at >= datetime.now(UTC) - timedelta(days=30),
               calls.kind == "call", calls.user_id == user_id)
        .group_by(Tx.id, Tx.credits)
    )
    amounts = {"ai": ZERO, "web_research": ZERO}
    for _, movement, total, web in rows:
        for key, value in credits.split(total or ZERO, web or ZERO, -movement).items():
            amounts[key] += value
    parts: list[dict[str, str]] = credits.receipt(sum(amounts.values(), ZERO), ZERO, amounts)["breakdown"]
    return parts


def _entry(row: Tx) -> dict[str, Any]:
    return {"at": row.created_at.isoformat(), "kind": row.kind, "channel": row.channel,
            "label": "Expert welcome" if row.activity == "expert_welcome" else LABELS[row.kind],
            "credits": display(row.credits)}


async def snapshot(session: AsyncSession, user_id: uuid.UUID, before: int | None, welcome: bool) -> dict[str, Any]:
    account = await credits.wallet(session, user_id)
    notice = await credits.take_welcome(session, user_id) if welcome else None
    filters = (Tx.user_id == user_id, Tx.kind != "call", Tx.activity.is_distinct_from("shadow"))
    totals = dict((await session.execute(select(Tx.kind, func.sum(Tx.credits)).where(*filters).group_by(Tx.kind))).all())
    history = select(Tx).where(*filters).order_by(Tx.id.desc()).limit(PAGE_SIZE + 1)
    if before is not None:
        history = history.where(Tx.id < before)
    rows = list(await session.scalars(history))
    return {
        "enabled": True, "balance": display(account.balance), "low": account.balance < setting("LOW", 20),
        "welcome": notice, "can_buy": False, "support": os.getenv("CREDITS_SUPPORT_CONTACT") or "ramana@askwi.ai",
        "totals": {"welcome": display(totals.get("grant", ZERO)), "added_by_wi": display(totals.get("topup", ZERO)),
                   "purchased": display(totals.get("purchase", ZERO)), "used": display(-totals.get("charge", ZERO))},
        "by_activity_30d": await _breakdown(session, user_id),
        "activity": [_entry(row) for row in rows[:PAGE_SIZE]],
        "next": rows[PAGE_SIZE - 1].id if len(rows) > PAGE_SIZE else None,
    }


@router.get("", response_model=dict)
async def get_usage(response: Response, user: User = CurrentUser, before: int | None = None,
                    welcome: bool = False, summary: bool = False) -> dict[str, Any]:
    response.headers["Cache-Control"] = "private, no-store"
    if not visible(user.id):
        return {"enabled": False, "can_buy": False}
    try:
        async with db_manager.session() as session:
            if summary:
                account = await credits.wallet(session, user.id)
                notice = await credits.take_welcome(session, user.id) if welcome else None
                return {"enabled": True, "balance": display(account.balance), "welcome": notice}
            return await snapshot(session, user.id, before, welcome and before is None)
    except Exception as exc:
        logger.exception("Could not read credit summary")
        raise HTTPException(503, detail=credits.UNAVAILABLE) from exc
