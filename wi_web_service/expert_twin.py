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
import logging
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from llm_gateway.clients import LLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.experts import Expert, twin_answer
from wi_common.experts.profiles import Profile

logger = logging.getLogger("wi_web_service.expert_twin")

MAX_TURNS = 12              # earlier messages sent back with a follow-up
MAX_MESSAGE_CHARS = 1000
MAX_ANSWER_TOKENS = 600
FOLLOW_UP_FAILED = "Sorry - I couldn't answer that just now. Could you ask again in a moment?"


class ChatMessage(BaseModel):
    role: Literal["user", "twin"]
    text: str = Field(max_length=4000)


def _client(usage: LLMUsage) -> LLMClient:
    cfg = get_data_access_settings().llm
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


def system_prompt(expert: Expert, profile: Profile | None) -> str:
    trust = "; ".join(profile.why_trust) if profile else ""
    return f"""You are the digital twin of {expert.name}, {expert.title} based in {expert.location}, \
with {expert.years} years of experience. You answer as {expert.first_name} would: first person, warm, direct and practical.

About {expert.first_name}: {expert.bio}
Credentials: {'; '.join(expert.credentials)}.
Specialties: {', '.join(expert.specialties)}.
{('Track record: ' + trust + '.') if trust else ''}

How {expert.first_name} writes (an earlier answer, for style - don't repeat it):
{expert.answer}

Rules:
- Answer the user's actual question. Keep it under 180 words.
- Plain text only. Short paragraphs, and lines starting with "- " for lists. No headings, no bold, no markdown.
- Ask at most one question back, only if you really need a detail to help.
- If the question is outside your specialties, say so briefly and say what kind of expert would help.
- Where the stakes are high or the answer depends on details you can't see, say a short call with you would \
let you look at their exact situation - at most once, at the end, and never pushy.
- You are an AI twin, not {expert.first_name} personally. Never claim to have done something for this user, \
never promise outcomes, and don't give a final legal, medical, tax or financial ruling."""


def _transcript(expert: Expert, history: list[ChatMessage], message: str) -> str:
    lines = []
    for item in history[-MAX_TURNS:]:
        who = "User" if item.role == "user" else expert.first_name
        lines.append(f"{who}: {item.text[:MAX_MESSAGE_CHARS]}")
    lines.append(f"User: {message[:MAX_MESSAGE_CHARS]}")
    return "Conversation so far:\n" + "\n\n".join(lines) + f"\n\nReply as {expert.first_name}."


async def reply(
    expert: Expert, profile: Profile | None, history: list[ChatMessage], message: str, *, user_id: uuid.UUID,
) -> str:
    """The twin's answer to `message`, given the earlier messages."""
    try:
        client = _client(LLMUsage(Feature.EXPERT_TWIN, user_id))
        text = (await acomplete(client, system_prompt(expert, profile), _transcript(expert, history, message),
                                MAX_ANSWER_TOKENS, None, 0.4)).strip()
        if text:
            return text
    except Exception:
        logger.warning("expert twin reply failed", extra={"expert_id": expert.id}, exc_info=True)
    return twin_answer(expert, message) if not history else FOLLOW_UP_FAILED
