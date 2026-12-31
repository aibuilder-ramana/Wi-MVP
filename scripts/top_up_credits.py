"""Owner-only top-ups. Run from the repository root with python -m scripts.top_up_credits --help."""
import argparse
import asyncio
import getpass
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

from wi_common import credits
from wi_common.db.models import CreditTransaction, CreditWallet, User
from wi_common.db.session import db_manager

ACCESS_LOG = Path(__file__).resolve().parents[1] / "docs/security/ACCESS_LOG.md"


def audit(reference: str, action: str) -> None:
    # Only opaque references belong here. The reason stays in the private ledger.
    who = re.sub(r"[^a-zA-Z0-9_.-]", "_", getpass.getuser())
    with ACCESS_LOG.open("a", encoding="utf-8") as log:
        log.write(f"| {datetime.now(UTC).date()} | {who} | Wi Credits top-up {reference} | {action} |\n")


def masked(user: User) -> str:
    phone = "…" + user.phone_number[-4:] if user.phone_number else "no phone"
    email = user.email[:1] + "…@…" if user.email else "no email"
    return f"{phone}, {email}"


async def run(user_id: UUID, amount: Decimal, reason: str, reference: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", reference):
        raise ValueError("Use an opaque reference containing letters, numbers, underscores or hyphens")
    credits.validate_top_up(amount, reference, reason)
    audit(reference, "Requested masked account and balance preview")
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if not user or not credits.eligible(user):
            raise ValueError("Unknown or ineligible account")
        existing = await session.scalar(select(CreditTransaction).where(
            CreditTransaction.kind == "topup", CreditTransaction.reference == reference))
        if existing:
            if (existing.user_id, existing.credits, existing.note) != (user_id, amount, reason):
                raise ValueError("This top-up reference is already in use")
            print("Already applied. Balance unchanged.")
            return
        account = await credits.wallet(session, user_id, admin=True)
        before = account.balance
        identity = (user.email, user.phone_number)
        print(f"{user_id} ({masked(user)})  {before:f} + {amount:f} → {before + amount:f} credits")
        await session.rollback()  # Preview must not create a wallet on cancellation.
    if input(f"Type {reference} to confirm this top-up: ").strip() != reference:
        print("Cancelled. Balance unchanged.")
        return
    async with db_manager.session() as session:
        user = await session.get(User, user_id, with_for_update=True)
        if not user or not credits.eligible(user) or identity != (user.email, user.phone_number):
            raise ValueError("Account changed. Preview again.")
        await credits.wallet(session, user_id, admin=True)
        account = await session.get(CreditWallet, user_id, with_for_update=True, populate_existing=True)
        if not account or account.balance != before:
            raise ValueError("Balance changed. Preview again.")
        balance = await credits.top_up(session, user_id, amount, reference, reason)
    print(f"Top-up recorded. Balance {balance:f} credits.")
    audit(reference, f"Added {amount:f} credits to one account")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_id", type=UUID)
    parser.add_argument("amount")
    parser.add_argument("--reason", required=True, help="Short internal reason without personal information")
    parser.add_argument("--reference", required=True, help="Unique reference such as topup-2027-01-05-001")
    args = parser.parse_args()
    try:
        asyncio.run(run(args.user_id, Decimal(args.amount), args.reason.strip(), args.reference))
    except InvalidOperation:
        parser.error("Invalid credit amount")
    except ValueError as exc:
        parser.error(str(exc))
