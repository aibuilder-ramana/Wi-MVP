"""Short-lived signed challenge tokens (X04).

The challenge endpoint answers once; the verdict must save the same question
and answer without a new table. The token is signed with the session secret,
expires in 30 minutes, names the expert and is verified against the session's
expert before anything is written. It carries only the expert's own text.
"""
import time
import uuid
from typing import Any

import jwt
from jwt import PyJWTError

from wi_web_service.auth.session import JWT_ALGORITHM
from wi_web_service.config import get_settings

CHALLENGE_TTL_SECONDS = 30 * 60
TOKEN_TYPE = "twin_challenge"  # noqa: S105 - a token type, not a secret


def sign(expert_id: uuid.UUID, question: str, answer: str, grounding: str,
         used_source_ids: list[str]) -> str:
    now = int(time.time())
    payload = {
        "typ": TOKEN_TYPE,
        "expert_id": str(expert_id),
        "question": question,
        "answer": answer,
        "grounding": grounding,
        "used_source_ids": used_source_ids,
        "iat": now,
        "exp": now + CHALLENGE_TTL_SECONDS,
    }
    return jwt.encode(payload, get_settings().session.secret_key, algorithm=JWT_ALGORITHM)


def read(token: str, expert_id: uuid.UUID) -> dict[str, Any] | None:
    try:
        data = jwt.decode(token, get_settings().session.secret_key, algorithms=[JWT_ALGORITHM])
    except PyJWTError:
        return None
    if (data.get("typ") != TOKEN_TYPE or data.get("expert_id") != str(expert_id)
            or not isinstance(data.get("question"), str) or not isinstance(data.get("answer"), str)):
        return None
    return data
