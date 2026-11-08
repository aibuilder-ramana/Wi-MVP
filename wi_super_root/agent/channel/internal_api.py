"""Internal endpoint wi_web_service calls right after a Google connection
goes ACTIVE - either path (web-first /auth/callback, or a WhatsApp-first
user clicking the connect link sent by not_connected_message/
connect_account) funnels through that same callback. Without this, a
WhatsApp-first user who clicked a connect link lands on a website page
(/workspace) after Google's consent screen - a dead end on their phone's
browser unless they manually switch back to WhatsApp and re-ask whatever
they originally asked. Confirmed live as a real, repeated point of
confusion.

Internal-only (no auth) - reachable only via Railway's private network
(wi-web-service calls wi-super-root.railway.internal, see wi_web_service/
config's super_root_url), never exposed publicly. Same trust model as
every other cross-service call in this codebase (wi_web_service's own
internal/ingestion calls).
"""
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from langchain_core.messages import HumanMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy import text
from wi_rag.graph import get_graph_service
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.utils.phone import find_user_by_phone, national_number

from ..checkpointer import get_checkpointer
from ..graph import ainvoke_agent, get_agent_graph
from ..helpers._google_connection import CONNECT_ARTIFACT_KIND
from ..helpers.meta_tool import send_reply_buttons_message, send_text_message
from ..pipeline import send_agent_reply

logger = logging.getLogger("wi_super_root.agent.channel.internal_api")

router = APIRouter(prefix="/internal")

CONNECTED_MESSAGE = "You're connected! ✅"


class GoogleConnectedRequest(BaseModel):
    user_id: str


def question_awaiting_connection(messages) -> Optional[str]:
    """The question to replay, or None. Pure, so it can be tested without a graph.

    A question is replayed ONLY if the turn it started ended in the IMPLICIT connect
    prompt: some Google-needing tool ran, found no usable connection, and returned a
    not_connected_message (a ToolMessage whose artifact is of kind CONNECT_ARTIFACT_KIND
    and whose tool is not connect_account). Anything else means there is nothing
    waiting for the connection:

    - the question was already answered (the user asked about Papikondalu, got an
      answer, and connected Gmail later from the website - 2026-11-08: the answered
      question was run again and answered a second time);
    - the user just asked to connect (connect_account, the EXPLICIT kind - replaying
      "connect my google" after they finished connecting is pointless);
    - no tool was involved at all.

    Only the most recent human message is considered. If the user sent other messages
    after the connect prompt, the latest one is the one examined, and if that one was
    answered normally nothing is replayed - better to skip a replay than to answer
    something twice.
    """
    turn_tools = []
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            for tool_message in turn_tools:
                artifact = getattr(tool_message, "artifact", None)
                if (
                    tool_message.name != "connect_account"
                    and isinstance(artifact, dict)
                    and artifact.get("kind") == CONNECT_ARTIFACT_KIND
                ):
                    return message.content
            return None
        if isinstance(message, ToolMessage):
            turn_tools.append(message)
    return None


async def _last_human_message(user_id: uuid.UUID) -> Optional[str]:
    """The question to replay after Google connects - see question_awaiting_connection
    for when there is one."""
    graph = get_agent_graph()
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(user_id)}})
    messages = snapshot.values.get("messages", []) if snapshot and snapshot.values else []
    return question_awaiting_connection(messages)


@router.post("/google-connected")
async def google_connected(body: GoogleConnectedRequest) -> dict:
    user_id = uuid.UUID(body.user_id)
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        # No WhatsApp number on this account at all (a pure website
        # signup) - nothing to notify, not an error.
        return {"notified": False}

    send_text_message(user.phone_number, CONNECTED_MESSAGE)

    last_question = await _last_human_message(user_id)
    if not last_question:
        return {"notified": True, "replayed": False}

    # Meta's native "typing..." indicator can only attach to a real
    # inbound message (mark_read_with_typing_indicator takes a
    # message_id) - there is none here, this whole flow starts from an
    # HTTP call out of wi_web_service, not a WhatsApp webhook event. The
    # replay below runs a real agent turn (LLM + possibly a live Gmail/
    # Calendar call), genuinely taking a few seconds - without some
    # signal in between, confirmed live as a real UX problem: it reads
    # as nothing happening, so the user assumes they need to resend.
    # An explicit text message is the only signal this path can give.
    send_text_message(user.phone_number, "Let me get that for you...")

    try:
        # ainvoke_agent returns an AgentReply (text and/or buttons), not a string.
        reply = await ainvoke_agent(user_id, user.phone_number, last_question)
        await send_agent_reply(send_text_message, send_reply_buttons_message, user.phone_number, reply)
    except Exception:
        logger.error("replay after google-connected failed", exc_info=True, extra={"user_id": str(user_id)})
        return {"notified": True, "replayed": False}

    return {"notified": True, "replayed": True}


@router.get("/test-user-state/{phone_number}")
async def test_user_state(phone_number: str):
    """TEMPORARY, read-only, test-only: reports whether a User row exists
    for a phone number and, if so, its id/name/phone_number as stored -
    debugging why a number keeps re-triggering presignup's confirm_signup
    (see presignup_graph.py) instead of being recognized as already
    signed up on its second+ message. Remove once resolved.
    """
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
    if user is None:
        return {"status": "no_user"}
    return {
        "status": "ok", "user_id": str(user.id), "name": user.name,
        "stored_phone_number": user.phone_number,
    }


async def _delete_presignup_thread(session, phone_number: str) -> None:
    """Deletes the LangGraph thread presignup_graph keys by raw phone
    digits (thread_id=from_number, see onboarding/__init__.py's
    handle_presignup) - a different key space from the main agent's own
    thread_id=str(user_id), so it needs its own direct delete rather than
    get_checkpointer().adelete_thread(), which only takes one thread_id at
    a time and can't be pointed at this one without already knowing the
    exact digit string Meta sent. Confirmed live (2026-11-05): leaving
    this standing across repeated test wipe/re-signup cycles accumulates
    history, and the react_agent then sometimes answers "you're in" from
    that memory without actually re-calling confirm_signup - no account
    gets created and no real wi_welcome_v1 template gets sent, with
    nothing to show for it in Postgres.
    """
    national = national_number(phone_number)
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        await session.execute(text(f"DELETE FROM {table} WHERE thread_id LIKE :pat"), {"pat": f"%{national}"})


@router.delete("/test-conversation/{phone_number}")
async def delete_test_conversation(phone_number: str):
    """TEMPORARY, test-only: wipes this phone number's LangGraph
    conversation memory - BOTH threads a number can accumulate: the main
    agent's (thread_id=str(user_id)) and presignup's own (see
    _delete_presignup_thread). This is the one piece of state neither
    wi_web_service's DELETE /api/me nor the user_id-keyed checkpoint
    delete reaches, since LangGraph's AsyncPostgresSaver manages its own
    schema with no FK relationship to the users table at all. Call this
    BEFORE DELETE /api/me if the user row is also being removed - the
    user_id thread still needs a live User row to resolve. Remove once
    run (or keep - see wipe_everything below for the all-in-one version).
    """
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        await _delete_presignup_thread(session, phone_number)
        await session.commit()
    if user is None:
        return {"status": "ok", "user_id": None, "presignup_thread_cleared": True}
    await get_checkpointer().adelete_thread(str(user.id))
    return {"status": "ok", "user_id": str(user.id), "presignup_thread_cleared": True}


@router.delete("/wipe-everything/{phone_number}")
async def wipe_everything(phone_number: str):
    """TEMPORARY, test-only: one call to fully reset a test number back to
    "never existed" - everything DELETE /api/me plus the two checkpoint
    cleanup endpoints above do, combined, since doing all three by hand
    every retest cycle is exactly how the presignup-thread gap above went
    unnoticed for as long as it did. In order: both LangGraph threads
    (presignup's phone-keyed one and the main agent's user_id-keyed one),
    then this user's Graphiti graph (no FK to Postgres), then the User row itself - which
    cascades (DB-level ON DELETE CASCADE) to its GoogleConnection, every
    Nudges table, DeadlineSuggestion, everything else keyed off user_id.
    404 if the number never had an account - still clears any leftover
    presignup thread in that case, since that's phone-keyed and can exist
    with no User row at all. Remove once this number stops needing
    repeat wipes.
    """
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        await _delete_presignup_thread(session, phone_number)
        await session.commit()
    if user is None:
        return {"status": "ok", "user_id": None, "had_account": False, "presignup_thread_cleared": True}
    await get_checkpointer().adelete_thread(str(user.id))
    graph_deleted = False
    try:
        await get_graph_service().delete_user(user.id)
        graph_deleted = True
    except Exception:
        logger.error("wipe_everything: graph delete failed for %s", user.id, exc_info=True)
    async with db_manager.session() as session:
        await session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": str(user.id)})
        await session.commit()
    return {
        "status": "ok", "user_id": str(user.id), "had_account": True,
        "presignup_thread_cleared": True, "main_thread_cleared": True, "graph_deleted": graph_deleted,
    }
