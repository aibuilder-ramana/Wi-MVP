"""The per-expert daily cap for training calls (A8's default: 200 a day).

The gateway already enforces the global daily spend; this second check keeps
one expert's training from using the whole pool. It reads the gateway's own
llm_usage rows for this expert and the training feature, so it works across
replicas. The check is approximate by design: calls already in flight still
finish.
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.usage import Feature
from wi_common.db.models import LLMUsageDaily
from wi_web_service.expert_onboarding.router import fail

TRAINING_CALLS_PER_DAY = 200


async def ensure(session: AsyncSession, user_id: uuid.UUID, *, extra: int = 1) -> None:
    """429 `twin_budget` when this expert is at the cap for today."""
    used = await session.scalar(
        select(func.coalesce(func.sum(LLMUsageDaily.calls), 0)).where(
            LLMUsageDaily.user_id == user_id,
            LLMUsageDaily.feature == Feature.EXPERT_TWIN_TRAINING.value,
            LLMUsageDaily.day == datetime.now(UTC).date(),
        )
    )
    if int(used or 0) + extra > TRAINING_CALLS_PER_DAY:
        fail(429, "twin_budget")
