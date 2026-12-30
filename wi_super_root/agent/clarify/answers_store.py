"""Answers to Wi's clarifying questions (clarification_answers), kept per
user, topic and fact. A newer answer supersedes the older one, which stays
as history. "Not sure" is kept as asked_unknown; it is asked again next
time (owner, 2026-12-30), and the answer shows it under "You weren't sure
about". Never raises: a failed write only means less history."""
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import update

from wi_common.db.models import ClarificationAnswer
from wi_common.db.session import db_manager
from wi_super_root.agent.clarify.question import Check

logger = logging.getLogger("wi_super_root.agent.clarify.answers_store")


def rows_for(user_id: uuid.UUID, check: Check, request: str, now: datetime) -> list[ClarificationAnswer]:
    """What their reply to Wi's questions settled: the facts it gave
    (answered) and the ones it didn't (asked_unknown)."""
    asked = {q.key: q.ask for q in check.unsure}
    rows = [
        ClarificationAnswer(id=uuid.uuid4(), user_id=user_id, topic=check.topic[:80], request=request[:300],
                            fact=fact[:40], question=asked.get(fact, fact)[:200], status="answered",
                            answer=quote[:300], asked_at=now, answered_at=now)
        for fact, quote in check.known if fact not in check.from_profile
    ]
    rows += [
        ClarificationAnswer(id=uuid.uuid4(), user_id=user_id, topic=check.topic[:80], request=request[:300],
                            fact=q.key[:40], question=q.ask[:200], status="asked_unknown", answer=None,
                            asked_at=now, answered_at=now)
        for q in check.unsure
    ]
    return list({r.fact: r for r in reversed(rows)}.values())[::-1]   # one per fact


async def record(user_id: uuid.UUID, check: Check, request: str) -> None:
    now = datetime.now(UTC)
    rows = rows_for(user_id, check, request, now)
    if not rows:
        return
    try:
        async with db_manager.session() as session:
            await session.execute(
                update(ClarificationAnswer)
                .where(ClarificationAnswer.user_id == user_id, ClarificationAnswer.topic == check.topic[:80],
                       ClarificationAnswer.fact.in_([r.fact for r in rows]),
                       ClarificationAnswer.superseded_at.is_(None))
                .values(superseded_at=now))
            session.add_all(rows)
            await session.commit()
    except Exception:
        logger.warning("could not keep the answers to Wi's questions", exc_info=True)
