"""The expert's digital twin in the Wi Expert chat (demo).

The user's question is the chat's first message; the twin answers it and
any follow-ups, in the expert's own voice. The experts are fictional
(wi_common.experts), so the "twin" is the model playing that expert from
their profile, with their pre-written answer as a sample of their style.

The conversation lives in the browser and is sent with each message, so
nothing new is stored. Each call goes through llm_gateway (the $5/day
budget applies) and is attributed to EXPERT_TWIN. If the model fails,
the first answer falls back to the expert's pre-written one
(wi_common.experts.twin_answer); a follow-up gets a short apology.
"""
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from llm_gateway.clients import LLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.experts import Expert, twin_answer
from wi_common.experts import reply as twin_reply
from wi_common.experts.profiles import Profile

logger = logging.getLogger("wi_web_service.experts.whatsapp_twin")

MAX_TURNS = 12              # earlier messages sent back with a follow-up
MAX_MESSAGE_CHARS = 1000
MAX_ANSWER_TOKENS = 1500
FOLLOW_UP_FAILED = "Sorry - I couldn't answer that just now. Could you ask again in a moment?"


class ChatMessage(BaseModel):
    role: Literal["user", "twin"]
    text: str = Field(max_length=4000)


def _client(usage: LLMUsage) -> LLMClient:
    cfg = get_data_access_settings().llm
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {"name": "twin_reply", "strict": True, "schema": twin_reply.json_schema()},
}


def system_prompt(expert: Expert, profile: Profile | None) -> str:
    trust = "; ".join(profile.why_trust) if profile else ""
    return f"""You are the digital twin of {expert.name}, {expert.title} based in {expert.location}, \
with {expert.years} years of experience. You answer as {expert.first_name} would, in first person: like a real \
expert consultation - understand their problem, give structured, actionable advice, and guide the next step.

About {expert.first_name}: {expert.bio}
Credentials: {'; '.join(expert.credentials)}.
Specialties: {', '.join(expert.specialties)}.
{('Track record: ' + trust + '.') if trust else ''}

{twin_reply.RULES}

Also:
- If the question is outside your specialties, say so in the summary and what kind of expert would help; keep the rest short.
- You are an AI twin, not {expert.first_name} personally. The live consultation is with {expert.first_name} \
personally. Never claim to have done something for this user, never promise outcomes, and don't give a final \
legal, medical, tax or financial ruling - separate general information from what depends on their situation.

Reply with JSON only."""


def _transcript(expert: Expert, history: list[ChatMessage], message: str) -> str:
    lines = []
    for item in history[-MAX_TURNS:]:
        who = "User" if item.role == "user" else expert.first_name
        lines.append(f"{who}: {item.text[:MAX_MESSAGE_CHARS]}")
    lines.append(f"User: {message[:MAX_MESSAGE_CHARS]}")
    return "Conversation so far:\n" + "\n\n".join(lines) + f"\n\nReply as {expert.first_name}."


@dataclass(frozen=True)
class Answer:
    text: str                                   # plain text: for the history, and the fallback
    structured: dict[str, Any] | None = None    # twin_reply.TwinReply as a dict, when there is one


async def reply(
    expert: Expert, profile: Profile | None, history: list[ChatMessage], message: str, *, user_id: uuid.UUID,
) -> Answer:
    """The twin's answer to `message`, given the earlier messages."""
    try:
        client = _client(LLMUsage(Feature.EXPERT_TWIN, user_id))
        raw = await acomplete(client, system_prompt(expert, profile), _transcript(expert, history, message),
                              MAX_ANSWER_TOKENS, RESPONSE_FORMAT, 0.4)
        parsed = twin_reply.parse(json.loads(raw))
        if parsed is not None:
            return Answer(twin_reply.to_text(parsed), parsed.model_dump())
        logger.warning("expert twin reply failed validation", extra={"expert_id": expert.id})
    except Exception:
        logger.warning("expert twin reply failed", extra={"expert_id": expert.id}, exc_info=True)
    return Answer(twin_answer(expert, message) if not history else FOLLOW_UP_FAILED)
