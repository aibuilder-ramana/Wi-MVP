"""email_triage rows: ids and the decision only (see the model's docstring)."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Sequence

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import EmailTriage, GoogleConnection, User
from wi_common.db.models.email_triage import RETENTION_DAYS


async def already_triaged(session: AsyncSession, user_id: uuid.UUID, source_id: uuid.UUID) -> bool:
    row = await session.execute(
        select(EmailTriage.id).where(EmailTriage.user_id == user_id, EmailTriage.source_id == source_id)
    )
    return row.first() is not None


async def own_addresses(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    rows = await session.execute(select(GoogleConnection.google_email).where(GoogleConnection.user_id == user_id))
    return {e.lower() for e in rows.scalars().all() if e}


async def first_name(session: AsyncSession, user_id: uuid.UUID) -> str:
    name = (await session.execute(select(User.name).where(User.id == user_id))).scalar_one_or_none()
    return (name or "").split(" ")[0]


async def save(
    session: AsyncSession, *, user_id: uuid.UUID, source_id: uuid.UUID, message_id: str, thread_id: str,
    decision: str, urgent: bool, received_at: datetime, model: str, prompt_version: str,
    now: Optional[datetime] = None,
) -> None:
    """Inserts the decision (a duplicate event is a no-op) and drops this
    user's rows older than RETENTION_DAYS."""
    await session.execute(
        insert(EmailTriage).values(
            id=uuid.uuid4(), user_id=user_id, source_id=source_id, message_id=message_id,
            thread_id=thread_id or "", decision=decision, urgent=urgent, received_at=received_at,
            model=model[:64], prompt_version=prompt_version[:32],
        ).on_conflict_do_nothing(constraint="uq_email_triage_user_source")
    )
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    await session.execute(
        delete(EmailTriage).where(EmailTriage.user_id == user_id, EmailTriage.received_at < cutoff)
    )


async def recent(
    session: AsyncSession, user_id: uuid.UUID, decisions: Sequence[str], since: datetime, limit: int = 15,
) -> List[EmailTriage]:
    """Newest first, urgent ones ahead of the rest."""
    rows = await session.execute(
        select(EmailTriage)
        .where(EmailTriage.user_id == user_id, EmailTriage.decision.in_(decisions), EmailTriage.received_at >= since)
        .order_by(EmailTriage.urgent.desc(), EmailTriage.received_at.desc())
        .limit(limit)
    )
    return list(rows.scalars().all())
