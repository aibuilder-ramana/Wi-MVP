"""Exact, code-computed financial aggregations - real SQL SUM/COUNT/
GROUP BY against the financial_transactions ledger (see
wi_data_access/models/finance.py), replacing asking an LLM to add up
amounts from a text fact list itself, which was found (2026-09,
golden-dataset testing) to get totals and top-merchant/bank-comparison
questions wrong even when every underlying fact was present and correct -
the arithmetic itself was the failure, not retrieval.
"""
import uuid
from datetime import datetime
from typing import Dict, List, Optional

from sqlalchemy import select

from wi_data_access.models import FinancialTransaction
from wi_data_access.utils.database import db_manager


async def _known_banks(user_id: uuid.UUID) -> List[str]:
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(FinancialTransaction.bank)
            .where(FinancialTransaction.user_id == user_id, FinancialTransaction.bank.is_not(None))
            .distinct()
        )).scalars().all()
    return [b for b in rows if b]


def _base_query(
    user_id: uuid.UUID,
    merchant: Optional[str],
    bank: Optional[str],
    since: Optional[datetime],
    until: Optional[datetime],
):
    stmt = select(FinancialTransaction).where(
        FinancialTransaction.user_id == user_id,
        FinancialTransaction.transaction_type != "refund",
    )
    if merchant:
        stmt = stmt.where(FinancialTransaction.merchant.ilike(f"%{merchant}%"))
    if bank:
        stmt = stmt.where(FinancialTransaction.bank.ilike(f"%{bank}%"))
    if since:
        stmt = stmt.where(FinancialTransaction.occurred_at >= since)
    if until:
        stmt = stmt.where(FinancialTransaction.occurred_at < until)
    return stmt


async def compute_finance_result(
    user_id: uuid.UUID,
    plan: Dict,
    since: Optional[datetime],
    until: Optional[datetime],
) -> Dict:
    metric = plan.get("finance_metric")
    merchant = plan.get("merchant")
    banks = plan.get("banks") or []
    # The classifier isn't perfectly deterministic even at temperature=0
    # (a real LLM API limit, not a logic bug) - across 3 identical calls
    # for "How much did I spend on HDFC Bank last week?" it put "HDFC
    # Bank" in `banks` once and in `merchant` twice. Since we independently
    # know the real bank names on file (from the ledger itself, not a
    # guess), a `merchant` value that's actually a known bank gets
    # corrected here rather than trusting whichever field the model
    # happened to pick that call.
    #
    # Two real gaps found via direct testing, both fixed by the same
    # broadened check below: (1) the original condition only ran when
    # `banks` was empty - "give me hdfc statement for past 1 week"
    # classified with BOTH merchant="HDFC" and banks=["HDFC"] set at
    # once, so this never fired and the leftover merchant filter (no real
    # merchant is named "HDFC") silently zeroed out every result even
    # though real HDFC Bank transactions existed in that window. (2) the
    # match itself was exact-equality only, which never catches "HDFC"
    # against the ledger's real value "HDFC Bank" - broadened to a
    # substring check either direction.
    if merchant:
        known = await _known_banks(user_id)
        if any(merchant.lower() in b.lower() or b.lower() in merchant.lower() for b in known):
            if not banks:
                banks = [merchant]
            merchant = None
    # A single named bank (not a comparison) must actually filter by it -
    # a real bug found via the full golden-suite run: "How much did I
    # spend on HDFC Bank last week?" was summing EVERY bank's spending
    # for that week (15122.03 instead of the correct 4747.83), because
    # only compare_banks ever read `banks` - every other metric silently
    # ignored a named bank entirely.
    single_bank = banks[0] if len(banks) == 1 else None

    async with db_manager.session() as session:
        if metric == "compare_banks" and banks:
            results = []
            for bank in banks:
                stmt = _base_query(user_id, merchant, bank, since, until)
                rows = (await session.execute(stmt)).scalars().all()
                total = sum(float(r.amount) for r in rows)
                results.append({"bank": bank, "total": round(total, 2), "count": len(rows)})
            return {"metric": "compare_banks", "results": results}

        if metric == "top_merchant":
            stmt = _base_query(user_id, None, single_bank, since, until)
            rows = (await session.execute(stmt)).scalars().all()
            totals: Dict[str, float] = {}
            for r in rows:
                totals[r.merchant] = totals.get(r.merchant, 0.0) + float(r.amount)
            if not totals:
                return {"metric": "top_merchant", "merchant": None, "total": 0}
            top = max(totals.items(), key=lambda kv: kv[1])
            return {"metric": "top_merchant", "merchant": top[0], "total": round(top[1], 2)}

        if metric == "max_transaction":
            # The single biggest individual payment - distinct from
            # top_merchant's per-merchant SUM above. Found via direct
            # testing: the classifier had no way to express this before,
            # so it picked the closest available option (top_merchant),
            # which summed a merchant's several transactions and returned
            # that total as if it were one payment.
            stmt = _base_query(user_id, merchant, single_bank, since, until)
            rows = (await session.execute(stmt)).scalars().all()
            if not rows:
                return {"metric": "max_transaction", "merchant": None, "bank": None, "amount": 0}
            biggest = max(rows, key=lambda r: float(r.amount))
            return {
                "metric": "max_transaction", "merchant": biggest.merchant, "bank": biggest.bank,
                "amount": round(float(biggest.amount), 2),
                "date": biggest.occurred_at.isoformat() if biggest.occurred_at else None,
            }

        if metric == "existence":
            stmt = _base_query(user_id, merchant, single_bank, since, until)
            rows = (await session.execute(stmt)).scalars().all()
            # Include count/total when found, not just a bare boolean - a
            # real grading gap found via the golden suite: "Have I made
            # any payments to AMAZON?" answered "Yes" (correct) but was
            # marked failing for omitting transaction details the result
            # never gave the phrasing step a chance to include.
            if not rows:
                return {"metric": "existence", "merchant": merchant, "bank": single_bank, "exists": False}
            total = sum(float(r.amount) for r in rows)
            return {
                "metric": "existence", "merchant": merchant, "bank": single_bank, "exists": True,
                "count": len(rows), "total": round(total, 2),
            }

        if metric == "count":
            stmt = _base_query(user_id, merchant, single_bank, since, until)
            rows = (await session.execute(stmt)).scalars().all()
            return {"metric": "count", "merchant": merchant, "bank": single_bank, "count": len(rows)}

        # Default: sum (also covers "how much did I spend [at X] [on bank Y] [last week]")
        stmt = _base_query(user_id, merchant, single_bank, since, until)
        rows = (await session.execute(stmt)).scalars().all()
        total = sum(float(r.amount) for r in rows)
        return {
            "metric": "sum", "merchant": merchant, "bank": single_bank,
            "total": round(total, 2), "count": len(rows),
        }
