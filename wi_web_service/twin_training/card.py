"""The expert's profile card: a short, always-present summary for the twin.

It is rebuilt only when its inputs change (profile, about-you, the source
snapshot or the kept points), tracked by inputs_hash. The card is the expert's
(D25): it is saved on twin_profile_card and deleted with the expert.
"""
import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.clients import acomplete
from wi_common.db.models import Expert, ExpertSource, TwinLearned, TwinProfileCard, TwinSource
from wi_web_service.config import get_settings

from . import llm

CARD_MAX_CHARS = 2500
KEPT_POINTS_MAX = 100

logger = logging.getLogger("wi_web_service.twin_training.card")


def profile_lines(profile: dict[str, Any]) -> str:
    """The profile fields the card and the prompt use, one per line."""
    lines = []
    for key, label in (("headline", "Headline"), ("about", "About"), ("city", "City"),
                       ("years_experience", "Years of experience")):
        if profile.get(key) not in (None, ""):
            lines.append(f"{label}: {profile[key]}")
    for key, label in (("expertise", "Expertise"), ("extras", "Also")):
        if profile.get(key):
            lines.append(f"{label}: {', '.join(str(x) for x in profile[key])}")
    return "\n".join(lines)


def about_text(expert: Expert) -> str:
    about = expert.about_you or {}
    if about.get("skipped"):
        return ""
    return str(about.get("answer") or "")[:4_000]


def inputs_hash(profile: dict[str, Any], about: str, source: str, kept: list[str]) -> str:
    payload = json.dumps({"profile": profile, "about": about, "source": source, "kept": kept},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def fallback_card(expert: Expert, profile: dict[str, Any], about: str, source: str, kept: list[str]) -> str:
    """What the card says when there is no model (mock mode or a failed call):
    the same facts, plainly, never invented."""
    full = " ".join(part for part in (expert.first_name, expert.last_name) if part) or "The expert"
    lines = [full]
    profile_text = profile_lines(profile)
    if profile_text:
        lines.append(profile_text)
    if about:
        lines.append(f"About: {about}")
    if source:
        lines.append(f"Source snapshot: {source[:600]}")
    if kept:
        lines.append("What the expert taught Wi:")
        lines.extend(f"- {point}" for point in kept)
    return "\n".join(lines)[:CARD_MAX_CHARS]


async def _kept_points(session: AsyncSession, expert_id: uuid.UUID) -> list[str]:
    """The points the expert confirmed, from active sources, in source order."""
    rows = (await session.execute(
        select(TwinLearned.text)
        .join(TwinSource, TwinSource.id == TwinLearned.source_id)
        .where(TwinSource.expert_id == expert_id, TwinSource.status == "active", TwinLearned.status == "kept")
        .order_by(TwinSource.created_at, TwinLearned.position)
        .limit(KEPT_POINTS_MAX)
    )).scalars()
    return list(rows)


async def _build_with_model(expert: Expert, profile: dict[str, Any], about: str, source: str,  # noqa: PLR0913
                            kept: list[str], user_id: uuid.UUID) -> str:
    system = (
        "You write the compact profile card of an expert for their AI twin. Use only the facts in the user "
        "message: the profile, what the expert told us, the snapshot of their own source and the points they "
        "confirmed. Never invent credentials, clients, results or experience. Write plain text, no Markdown "
        f"headings, at most {CARD_MAX_CHARS} characters. Keep the expert's own words where they matter."
    )
    full = " ".join(part for part in (expert.first_name, expert.last_name) if part) or "The expert"
    kept_text = "\n".join(f"- {point}" for point in kept) or "- none yet"
    user = (f"Expert: {full}\n\nProfile:\n{profile_lines(profile) or '- none'}\n\n"
            f"About the expert, in their words:\n{about or '- none'}\n\n"
            f"Source snapshot:\n{source[:8_000] or '- none'}\n\nConfirmed points:\n{kept_text}")
    return (await acomplete(llm.chat_client(user_id), system, user, 700, temperature=0.2)).strip()


async def ensure_card(session: AsyncSession, expert: Expert, *, user_id: uuid.UUID | None = None) -> str:
    """The card of this expert, building it (and saving it) only when its inputs changed."""
    profile = expert.profile or {}
    about = about_text(expert)
    source_row = await session.get(ExpertSource, expert.id)
    source = source_row.text if source_row is not None else ""
    kept = await _kept_points(session, expert.id)
    fingerprint = inputs_hash(profile, about, source, kept)

    row = await session.get(TwinProfileCard, expert.id)
    if row is not None and row.inputs_hash == fingerprint:
        return row.text

    text = fallback_card(expert, profile, about, source, kept)
    if get_settings().app.expert_twin_live():
        try:
            built = await _build_with_model(expert, profile, about, source, kept, user_id or expert.user_id)
            if built:
                text = built
        except Exception as error:  # noqa: BLE001 - the chat must keep working; the type only, never the prompt
            logger.warning("twin training: card failed",
                           extra={"expert_id": str(expert.id), "error": type(error).__name__})
    text = (text.strip() or fallback_card(expert, profile, about, source, kept))[:CARD_MAX_CHARS]

    if row is None:
        row = TwinProfileCard(expert_id=expert.id, text=text, inputs_hash=fingerprint, built_at=datetime.now(UTC))
        session.add(row)
    else:
        row.text, row.inputs_hash, row.built_at = text, fingerprint, datetime.now(UTC)
    await session.flush()
    return text
