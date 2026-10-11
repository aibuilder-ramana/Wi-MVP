"""Direct Meta Graph API webhook - the "View Briefs" interactive flow, and
the people-recommendation carousel's "Create Group Chat" follow-up.

template tap (type="button") -> send_list_message (5 brief categories)
list item tap (interactive.list_reply) -> that brief's underlying question
    is run through the exact same ack-then-reply-async answer_pipeline a
    typed free-text message gets (see _handle_message's "text" branch) -
    picking a brief IS asking its question, not a separate canned-answer
    path, so there's only one answer pipeline in this file, not two.

A multi-person recommendation carousel (see _send_recommendation_carousel)
is followed by a "Create Group Chat" prompt. Groups are invite-only (see
groups/reference's own docs) - there's no "create a group with these
people already in it" call, so the real flow spans several async
webhooks: button tap -> create_group() -> group_lifecycle_update webhook
(the group now exists, with an invite_link) -> send the pre-approved
Group-invite-link template to everyone -> group_participants_update
webhook per join -> once the first join lands, Wi sends a welcome message
into the group itself, grounded in the same reasons the carousel showed.
_PENDING_GROUPS/_ACTIVE_GROUPS/_LAST_RECOMMENDATION are the in-memory
handoff state between these steps - see their own docstring below for why
in-memory (not a DB table) is good enough here.

Entirely separate from the Twilio pipeline in main.py - see config.py's
MetaWhatsAppConfig docstring.
"""
import asyncio
import hashlib
import hmac
import logging
import uuid
from types import SimpleNamespace
from typing import Callable, Dict, Optional
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .answer_pipeline import ACK_MESSAGE, _DEMO_CONTACT_NUMBER, _answer_and_reply
from .config import get_settings
from .meta_whatsapp_sender import (
    create_group,
    mark_read_with_typing_indicator,
    send_button_message,
    send_carousel_message,
    send_group_invite_template,
    send_group_message,
    send_list_message,
    send_reply_carousel_message,
    send_text_message,
)
from .wi_social import _TARGET_SOCIAL_CANDIDATES, SocialProfile

logger = logging.getLogger("wi_super_root.meta_whatsapp_webhook")

router = APIRouter()

# In-memory only, not a DB table: a short-lived handoff between one
# webhook call and the next (carousel sent -> group button tapped -> group
# created -> invites sent -> first join -> welcome message), not data that
# needs to survive a restart. Safe as plain process memory because this
# service runs a single Railway replica (confirmed via describe-service:
# numReplicas=1) - a second replica would need this in Redis/Postgres
# instead, since each instance would have its own, inconsistent copy.
_LAST_RECOMMENDATION: Dict[str, dict] = {}  # from_number -> {"finalists", "question"}
_PENDING_GROUPS: Dict[str, dict] = {}  # subject -> {"requester", "finalists", "question"}
_ACTIVE_GROUPS: Dict[str, dict] = {}  # group_id -> {"welcomed", "finalists", "question"}
_SOCIAL_MATCHES: Dict[str, dict] = {}  # match_id -> {"requester", "candidate", "question"}

# wamid -> an asyncio.Event set by receive_webhook's status handling once
# that message is actually confirmed delivered - see _wait_for_delivery.
# Same in-memory-is-fine reasoning as the dicts above (single replica);
# unlike those, entries here are always short-lived (popped the moment
# they're waited on, win or timeout), never accumulating indefinitely.
_DELIVERY_EVENTS: Dict[str, asyncio.Event] = {}

BRIEFS = [
    {
        "id": "brief_day_ahead",
        "title": "Day Ahead Brief",
        "description": "What's on your schedule today",
        "question": "What's on my schedule for today?",
    },
    {
        "id": "brief_travel",
        "title": "Travel Brief",
        "description": "Upcoming trips and flights",
        "question": "What upcoming trips or flights do I have?",
    },
    {
        "id": "brief_finance",
        "title": "Finance Brief",
        "description": "Bills and financial updates",
        "question": "What bills or financial updates do I have?",
    },
    {
        "id": "brief_meetings",
        "title": "Meetings Brief",
        "description": "Upcoming meetings and appointments",
        "question": "What meetings or appointments do I have coming up?",
    },
    {
        "id": "brief_network",
        "title": "Network Brief",
        "description": "People to follow up with",
        "question": "Who should I be following up with or reaching out to?",
    },
]
_BRIEFS_BY_ID = {brief["id"]: brief for brief in BRIEFS}


@router.get("/webhooks/whatsapp-meta")
async def verify_webhook(request: Request):
    """Meta's one-time handshake when you save the webhook URL in the App
    Dashboard - echoes hub.challenge back only if hub.verify_token matches
    META_WHATSAPP_WEBHOOK_VERIFY_TOKEN.
    """
    params = request.query_params
    settings = get_settings().meta_whatsapp
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == settings.webhook_verify_token:
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification token mismatch")


async def _verify_meta_signature(request: Request, raw_body: bytes) -> None:
    settings = get_settings().meta_whatsapp
    if not settings.validate_signatures:
        return
    if not settings.app_secret:
        raise HTTPException(status_code=500, detail="META_WHATSAPP_APP_SECRET is not configured")

    signature = request.headers.get("x-hub-signature-256", "")
    expected = "sha256=" + hmac.new(settings.app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")


@router.post("/webhooks/whatsapp-meta")
async def receive_webhook(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    await _verify_meta_signature(request, raw_body)
    payload = await request.json()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for message in value.get("messages", []):
                try:
                    _handle_message(message, background_tasks)
                except Exception:
                    # An unhandled error here (e.g. the outbound send to
                    # Meta itself failing - expired token, bad request)
                    # must not propagate: Meta retries a non-2xx webhook
                    # response, resending the same message repeatedly
                    # (observed: 6 retries for one failed send) instead of
                    # the single clean failure a try/except turns it into.
                    logger.error(
                        "failed to handle inbound message", exc_info=True,
                        extra={"from_number": message.get("from", "")},
                    )
            # Groups metadata events (group_lifecycle_update,
            # group_participants_update, ...) arrive in the same payload
            # shape as regular messages, just under "groups" instead of
            # "messages" - see groups/webhooks's sample payloads. Requires
            # subscribing to those webhook fields separately in the Meta
            # App Dashboard (same screen "messages" was subscribed on).
            for group_event in value.get("groups", []):
                try:
                    _handle_group_event(group_event)
                except Exception:
                    logger.error(
                        "failed to handle group event", exc_info=True,
                        extra={"group_event_type": group_event.get("type", "")},
                    )
            # Delivery-status callbacks (sent/delivered/read/failed) for
            # OUTBOUND messages Wi itself sent - arrive in the same
            # payload shape, under "statuses" instead of "messages", on
            # the same "messages" webhook field subscription (no separate
            # subscription needed, confirmed live). This is what lets
            # _wait_for_delivery know a message actually reached the
            # phone, instead of guessing with a fixed sleep (see its
            # docstring for why a fixed delay wasn't reliable - a slower
            # image-heavy send can still be overtaken by a faster one
            # queued right after it, observed live as out-of-order
            # delivery).
            for status in value.get("statuses", []):
                wamid = status.get("id", "")
                if status.get("status") in ("delivered", "read") and wamid in _DELIVERY_EVENTS:
                    _DELIVERY_EVENTS[wamid].set()

    return {"status": "received"}


async def _wait_for_delivery(wamid: Optional[str], timeout: float = 10.0) -> None:
    """Blocks (async) until wamid's delivery-status webhook arrives, or
    timeout - the real fix for messages overtaking each other on the
    phone, replacing the old fixed time.sleep() guess. wamid is None when
    the preceding send itself failed or credentials aren't configured;
    nothing to wait for in that case. The timeout is a safety net, not
    the primary mechanism - if Meta's status callback is ever lost or
    delayed past it, sending still proceeds rather than hanging the
    background task forever; it just falls back to the old best-effort
    behavior for that one send instead of blocking indefinitely.
    """
    if not wamid:
        return
    event = asyncio.Event()
    _DELIVERY_EVENTS[wamid] = event
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning("delivery confirmation timed out, proceeding anyway", extra={"wamid": wamid})
    finally:
        _DELIVERY_EVENTS.pop(wamid, None)


async def _send_and_confirm(send_call: Callable[[], Optional[str]], timeout: float = 10.0) -> Optional[str]:
    """Runs a synchronous meta_whatsapp_sender call (e.g.
    lambda: send_carousel_message(to, body, cards)) off the event loop,
    then waits for its real delivery confirmation before returning -
    the building block for any sequence of sends that must land on the
    phone in order (see _send_recommendation_carousel, _send_social_
    match_carousel, and answer_pipeline.py's chunked answer delivery).
    Returns the wamid, in case a caller wants it for anything further.
    """
    wamid = await asyncio.to_thread(send_call)
    await _wait_for_delivery(wamid, timeout=timeout)
    return wamid


def _send_briefs_list(from_number: str) -> None:
    send_list_message(
        to_number=from_number,
        body_text="Pick a brief to read:",
        button_text="View Briefs",
        rows=[{"id": b["id"], "title": b["title"], "description": b["description"]} for b in BRIEFS],
    )


# This style's random variants skew heavily masculine-presenting by
# default (checked live: 13 of 16 arbitrary seeds read as male even with
# no beard at all - hair length is really the only strong gendered cue
# this style draws, and short hair dominates the random pool) - forcing
# beardProbability alone wasn't enough to stop a "Man" profile landing on
# a feminine-presenting illustration. Hand-picked instead: each seed
# below was rendered and visually confirmed to read clearly as one or
# the other, so a gender never lands on a contradicting avatar again.
_MALE_AVATAR_SEEDS = ["candidate1", "candidate2", "candidate3", "candidate5", "candidate7", "candidate9", "candidate12", "candidate15"]
_FEMALE_AVATAR_SEEDS = ["candidate4", "candidate8", "candidate11", "alpha", "beta", "gamma", "theta"]


def _illustrated_avatar_url(seed: str, gender: str = "") -> str:
    """A DiceBear "notionists" avatar - a cleaner, more human-proportioned,
    professional-looking illustration than the library's more cartoonish
    styles (compared live against "adventurer"/"micah" before picking
    this one). Wi Social only (see _realistic_avatar_url for Circle) -
    candidates here are mock/LLM-generated, not real people, so an
    illustration never risks looking like a claimed real photo.

    Picks deterministically from _MALE_AVATAR_SEEDS/_FEMALE_AVATAR_SEEDS
    (never the real seed/name) based on a hash of the opaque match_id, so
    the same candidate always gets the same avatar while still varying
    across different candidates within the correct gender's pool.
    """
    pool = _MALE_AVATAR_SEEDS if gender.strip().lower() == "man" else _FEMALE_AVATAR_SEEDS
    index = int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(pool)
    avatar_seed = pool[index]
    return (
        f"https://api.dicebear.com/9.x/notionists/png?seed={quote(avatar_seed)}&size=512"
        f"&backgroundColor=b6e3f4,c0aede,d1d4f9,ffd5dc,ffdfbf"
    )


def _realistic_avatar_url(seed: str) -> str:
    """A real photographic human face (Pravatar's curated stock photo
    set) for Wi Circle's carousel - these are real contacts, shown next
    to their real name, so a cartoon/illustrated avatar reads as a toy
    rather than a person. This is NOT that contact's actual photo (no API
    gives Wi access to a real WhatsApp user's profile picture) - it's a
    stand-in real-looking face, same honest limitation as Social's
    illustrated avatars not being the real candidate either, just a more
    photorealistic style since Circle's people are real and named.
    Seeded by the person's internal id (e.g. "per_00001"), never their
    name, so the same contact always gets the same face without their
    real name ever leaving the system.
    """
    return f"https://i.pravatar.cc/512?u={quote(seed)}"


async def _send_recommendation_carousel(from_number: str, finalists: list, question: str) -> None:
    """send_carousel_fn for _answer_and_reply - turns a "people" addendum's
    raw ctx.finalists (see expertise/__init__.py) into one native
    swipeable WhatsApp card per person, instead of the plain wa.me-link
    text block Twilio/SMS still get (see answer_pipeline.py's
    _answer_and_reply, which only takes this path when there are >=2
    finalists - the Carousel API itself requires a minimum of 2 cards).
    Capped at 2-3 people: the lower bound is that same >=2 gate, the
    upper bound mirrors step04_rerank_candidates.py's _FINALIST_COUNT (3)
    - sliced again here too, so this stays correct even if a caller ever
    passes a longer list from somewhere else. Never padded like Social is
    - shows exactly how many real matches exist, 0-3.
    """
    cards = []
    for finalist in finalists[:3]:
        person = finalist["person"]
        # The same grounded, evidence-based reason ctx.addendum's text is
        # built from (see expertise/__init__.py's docstring and
        # step07_write_recommendation.py) - not re-derived from
        # relationship/location, which would be a weaker, genuinely
        # different "why" than what the LLM actually found in their
        # evidence. Falls back to a plain relationship line (no
        # city/address - request was to drop that) only if a reason
        # genuinely wasn't produced for this person.
        reason = finalist.get("reason", "")
        if not reason:
            reason = (person.relationship or {}).get("type", "").replace("_", " ")
        # 160-char hard API limit on card body text - the prompt already
        # asks for well under this, but a card can't be dropped from the
        # carousel just because one reason ran long, so truncate instead
        # of failing the whole send.
        body_text = f"*{person.name}*" + (f"\n{reason}" if reason else "")
        if len(body_text) > 160:
            body_text = body_text[:157] + "..."

        prefill = f"Hi {person.name}, Wi mentioned you might be able to help with: {question}"
        cards.append({
            "image_url": _realistic_avatar_url(person.id),
            "body_text": body_text,
            "button_text": "Message",
            "button_url": f"https://wa.me/{_DEMO_CONTACT_NUMBER}?text={quote(prefill)}",
        })

    _LAST_RECOMMENDATION[from_number] = {"finalists": finalists, "question": question}

    # Explicit guard, not just relying on this function only ever being
    # called when answer_pipeline.py's own >=2 gate already passed - the
    # prompt must never go out on its own, only ever right after a real
    # multi-person carousel, so this stays true even if a future caller
    # of this function doesn't re-check that itself.
    if len(cards) < 2:
        await _send_and_confirm(lambda: send_carousel_message(
            to_number=from_number,
            body_text="People who know about this:",
            cards=cards,
        ))
        return

    # A carousel's images take real time for Meta to fetch before it's
    # actually delivered - sending the group-chat prompt right after used
    # to just sleep(3) and hope that was long enough, which wasn't
    # reliable (observed live: the prompt still sometimes arrived before
    # the carousel it's supposed to follow - out-of-order delivery on the
    # phone). Waiting for the carousel's own delivery-status webhook
    # instead of guessing a fixed delay is what actually fixes this (see
    # _send_and_confirm/_wait_for_delivery).
    await _send_and_confirm(lambda: send_carousel_message(
        to_number=from_number,
        body_text="People who know about this:",
        cards=cards,
    ))
    await _send_and_confirm(lambda: _send_create_group_prompt(from_number))


def _send_create_group_prompt(from_number: str) -> Optional[str]:
    return send_button_message(
        to_number=from_number,
        body_text="Want to start a group chat with everyone above? Wi will be in it too.",
        buttons=[{"id": "create_group_chat", "title": "Create Group Chat"}],
    )


def _create_group_for_last_recommendation(from_number: str) -> None:
    """Fires on the "Create Group Chat" button tap (see _handle_message's
    button_reply branch). Only starts the group - create_group()'s real
    result (success + invite_link, or failure) arrives later via a
    group_lifecycle_update webhook, handled in _handle_group_event.
    """
    settings = get_settings().meta_whatsapp
    if not settings.group_invite_template_name:
        logger.warning(
            "META_WHATSAPP_GROUP_INVITE_TEMPLATE_NAME not configured - skipping group creation",
            extra={"from_number": from_number},
        )
        send_text_message(from_number, "Group chat creation isn't set up yet - check back soon.")
        return

    pending = _LAST_RECOMMENDATION.get(from_number)
    if not pending or not pending["finalists"]:
        send_text_message(from_number, "I don't have a recent recommendation to build a group from - ask me something first.")
        return

    names = [f["person"].name for f in pending["finalists"]]
    # Group subject max 128 chars (see groups/reference) - also doubles as
    # the correlation key for the group_lifecycle_update webhook below,
    # since create_group()'s own synchronous response carries no usable
    # id and Meta's own request_id isn't something this call can set.
    subject = f"Wi Introduction: {', '.join(names)}"[:128]
    description = f"Wi connected you because: {pending['question']}"[:2048]

    _PENDING_GROUPS[subject] = {
        "requester": from_number,
        "finalists": pending["finalists"],
        "question": pending["question"],
    }
    logger.info("creating group", extra={"from_number": from_number, "subject": subject})
    create_group(subject, description)


def _handle_group_event(event: dict) -> None:
    event_type = event.get("type")

    if event_type == "group_create":
        subject = event.get("subject", "")
        group_id = event.get("group_id", "")
        invite_link = event.get("invite_link")
        pending = _PENDING_GROUPS.pop(subject, None)

        if not invite_link or not group_id:
            logger.error("group creation failed", extra={"subject": subject, "errors": event.get("errors")})
            if pending:
                send_text_message(pending["requester"], "Sorry, I couldn't create that group chat. Please try again.")
            return
        if pending is None:
            # Either a stale/duplicate webhook delivery, or this process
            # restarted between the button tap and this webhook landing
            # (see the module docstring - _PENDING_GROUPS is in-memory
            # only). Nothing to invite anyone to without knowing who.
            logger.warning(
                "group_create webhook with no matching pending request",
                extra={"subject": subject, "group_id": group_id},
            )
            return

        # Every synthetic finalist shares _DEMO_CONTACT_NUMBER (see
        # answer_pipeline.py) - deduping via a set means that one real
        # test number only gets one invite, not one per "person" it
        # stands in for.
        template_name = get_settings().meta_whatsapp.group_invite_template_name
        # Matches Template Library's "group_invite_link_concise" body text
        # ("Your {{1}} request with {{2}} is confirmed...") - update these
        # two strings (or add/remove entries) if a different Group invite
        # link template variant ends up used instead; see
        # send_group_invite_template's docstring for why the variable
        # count isn't the same across all of them.
        text_params = ["introduction", "Wi"]
        recipients = {pending["requester"], _DEMO_CONTACT_NUMBER}
        for number in recipients:
            send_group_invite_template(number, template_name, group_id, text_params)

        _ACTIVE_GROUPS[group_id] = {
            "welcomed": False,
            "finalists": pending["finalists"],
            "question": pending["question"],
        }
        logger.info("group created, invites sent", extra={"group_id": group_id, "recipients": list(recipients)})
        return

    if event_type == "group_participants_add":
        group_id = event.get("group_id", "")
        active = _ACTIVE_GROUPS.get(group_id)
        if not active or active["welcomed"]:
            return

        # Sends on the FIRST join, not once every expected participant
        # has joined - tracking an exact expected-vs-joined set adds real
        # complexity (participants can be identified by wa_id here, not
        # the phone number this module tracks everything else by) for a
        # welcome message that reads fine either way. Revisit if a real
        # multi-person group regularly has people trickling in slowly
        # enough that an early welcome reads oddly.
        active["welcomed"] = True
        names_and_reasons = "\n".join(
            f"- *{f['person'].name}*: {f.get('reason', '')}" for f in active["finalists"]
        )
        welcome = f"Welcome! I connected you all because: {active['question']}\n\n{names_and_reasons}"
        send_group_message(group_id, welcome)
        logger.info("sent group welcome message", extra={"group_id": group_id})
        return


def _social_card_text(candidate: SocialProfile, max_length: int) -> str:
    # No name, no location/address line, by request - the requester sees
    # only demographics (age/gender) and the actual "why" (category/bio/
    # tags) before anyone has accepted. The real name is still what's
    # used internally (_SOCIAL_MATCHES, the eventual group subject/
    # welcome message once consent is given) - it just never reaches
    # this card.
    bio = candidate["bio"]
    tags_line = ", ".join(candidate["tags"])
    body_text = (
        f"✅ *Verified by Wi*\n\n"
        f"{candidate['age']}  {candidate['gender']}\n\n"
        f"*Interested in:* {candidate['category'].title()}\n"
        f"{bio}\n\n"
        f"{tags_line}"
    )
    if len(body_text) <= max_length:
        return body_text
    # Carousel cards cap at 160 chars (vs. 1024 for a single reply-buttons
    # message) - trim the bio first since it's the most compressible part,
    # keeping the identity/category lines (which are already short) intact.
    overflow = len(body_text) - max_length + 3  # +3 for the "..." marker
    bio = bio[: max(0, len(bio) - overflow)].rstrip() + "..."
    return (
        f"✅ *Verified by Wi*\n\n"
        f"{candidate['age']}  {candidate['gender']}\n\n"
        f"*Interested in:* {candidate['category'].title()}\n"
        f"{bio}"
    )


async def _send_social_match_carousel(from_number: str, candidates: list, question: str) -> None:
    """Up to _TARGET_SOCIAL_CANDIDATES (3) as a swipeable carousel, each
    with its own Yes/No (see meta_whatsapp_sender.send_reply_carousel_
    message) - always the path taken for a Social match, since the
    agreed design always shows multiple people, never a single card.
    Carousel cards have no footer field (unlike a single reply-buttons
    message) - the privacy note goes in the carousel's own intro body
    text instead, once for the whole set rather than once per card.
    """
    cards = []
    for candidate in candidates[:_TARGET_SOCIAL_CANDIDATES]:
        match_id = uuid.uuid4().hex[:8]
        _SOCIAL_MATCHES[match_id] = {"requester": from_number, "candidate": candidate, "question": question}
        cards.append({
            "image_url": _illustrated_avatar_url(match_id, candidate["gender"]),
            "body_text": _social_card_text(candidate, max_length=160),
            "buttons": [
                {"id": f"social_yes:{match_id}", "title": "Yes"},
                {"id": f"social_no:{match_id}", "title": "No"},
            ],
        })

    await _send_and_confirm(lambda: send_reply_carousel_message(
        to_number=from_number,
        body_text="New people Wi can introduce you to - your name and number stay private unless you accept:",
        cards=cards,
    ))
    logger.info(
        "social match carousel sent",
        extra={"from_number": from_number, "candidate_count": len(cards)},
    )


def _handle_social_response(from_number: str, match_id: str, accepted: bool) -> None:
    match = _SOCIAL_MATCHES.pop(match_id, None)
    if match is None:
        logger.warning("social response with no matching pending match", extra={"from_number": from_number, "match_id": match_id})
        return

    if not accepted:
        # Mirrors the real "if one says no, the other never finds out"
        # rule from the plan - there's no second real person here to
        # protect (the candidate is mock data), but the requester still
        # gets a clean, non-judgmental close rather than silence.
        send_text_message(from_number, "No problem - I won't make the introduction.")
        return

    settings = get_settings().meta_whatsapp
    if not settings.group_invite_template_name:
        logger.warning(
            "META_WHATSAPP_GROUP_INVITE_TEMPLATE_NAME not configured - skipping social group creation",
            extra={"from_number": from_number},
        )
        send_text_message(from_number, "Group chat creation isn't set up yet - check back soon.")
        return

    candidate = match["candidate"]
    # A real second match would also need their own Yes before this
    # fires - the mock candidate has no real phone of their own to ask,
    # so accepting proceeds straight to the group, standing in for
    # "the other side already said yes" (see wi_social.py's module
    # docstring on this scope limitation).
    subject = f"Wi Social Intro: {candidate['name']}"[:128]
    description = f"Wi connected you because: {match['question']}"[:2048]

    # A SimpleNamespace with a .name attribute lets this reuse
    # _handle_group_event's existing group_create handling unchanged
    # (it reads finalist["person"].name) - same shape Circle's real
    # ExpertisePerson-backed finalists use, without needing a second,
    # parallel group-handling code path just for Social.
    fake_finalist = {"person": SimpleNamespace(name=candidate["name"]), "reason": candidate["bio"]}
    _PENDING_GROUPS[subject] = {
        "requester": from_number,
        "finalists": [fake_finalist],
        "question": match["question"],
    }
    logger.info("creating social group", extra={"from_number": from_number, "subject": subject})
    create_group(subject, description)


_ACK_FALLBACK_DELAY_SECONDS = 8


async def _run_with_ack_fallback(from_number: str, coro) -> None:
    """Lets the native typing indicator (fired unconditionally in
    _handle_message, before any of this runs) cover the first stretch of
    processing on its own, instead of immediately following it with
    ACK_MESSAGE - which, per Meta's own docs, dismisses the indicator the
    instant it's sent. Sending both back-to-back was killing the
    indicator on literally every message, not just some; what looked like
    "only the first message shows it" was just timing variance.

    Only falls back to the text ack if the real work is still running
    after _ACK_FALLBACK_DELAY_SECONDS, so a fast Social/brief reply relies
    on the indicator alone, and only a genuinely slow Circle answer still
    gets the explicit "still working on it" message.
    """
    task = asyncio.ensure_future(coro)
    done, _pending = await asyncio.wait({task}, timeout=_ACK_FALLBACK_DELAY_SECONDS)
    if task not in done:
        await asyncio.to_thread(send_text_message, from_number, ACK_MESSAGE)
    await task


def _ask(from_number: str, question: str, background_tasks: BackgroundTasks) -> None:
    """Routes a question - whether typed free-text or the question behind
    a tapped brief - through the real answer pipeline. Runs entirely in
    the background behind the typing indicator (see
    _run_with_ack_fallback): a real graph+LLM answer routinely takes well
    past what Meta will wait for a webhook response, so this only falls
    back to an explicit text ack if it's still running past the
    indicator's useful window.

    Always passes both carousel fns - Circle and Social are no longer an
    either/or routing decision (see answer_pipeline.py::_answer_and_reply,
    which runs both recommendation pipelines in parallel and sends
    whichever ones actually produced something). This also means a tapped
    brief can now surface a Social recommendation too, not just Circle -
    a real behavior change from before, where briefs were explicitly
    "always Circle, never Social discovery"; that special-casing no
    longer makes sense once every question gets the same unified
    treatment regardless of entry point.
    """
    background_tasks.add_task(
        _run_with_ack_fallback,
        from_number,
        _answer_and_reply(
            from_number, question, send_text_message, _send_recommendation_carousel, _send_social_match_carousel,
            confirm_delivery_fn=_wait_for_delivery,
        ),
    )


def _route_text_message(from_number: str, body: str, background_tasks: BackgroundTasks) -> None:
    """Entry point for a typed free-text message (not a brief, not a
    command) - same shape as _ask now that Circle vs Social is no longer
    a routing decision made here (see _ask's docstring): both
    recommendation pipelines run inside _answer_and_reply itself,
    independently of each other and of the main answer.
    """
    _ask(from_number, body, background_tasks)


def _handle_message(message: dict, background_tasks: BackgroundTasks) -> None:
    from_number = message.get("from", "")
    message_type = message.get("type")

    # Marks the inbound message read and shows WhatsApp's native
    # "typing..." under Wi's name immediately - every branch below sends
    # some kind of reply (list, card, carousel, or text), so this is safe
    # to fire unconditionally rather than special-casing it per message
    # type (see mark_read_with_typing_indicator's docstring for why this
    # doesn't replace the existing text ack for longer answers).
    message_id = message.get("id", "")
    if message_id:
        mark_read_with_typing_indicator(message_id)

    if message_type == "button":
        logger.info("view_briefs button tapped", extra={"from_number": from_number})
        _send_briefs_list(from_number)
        return

    if message_type == "interactive":
        interactive = message.get("interactive", {})

        list_reply = interactive.get("list_reply")
        if list_reply:
            brief_id = list_reply.get("id", "")
            brief = _BRIEFS_BY_ID.get(brief_id)
            logger.info("brief selected", extra={"from_number": from_number, "brief_id": brief_id})
            if brief is None:
                send_text_message(from_number, "Sorry, I didn't recognize that selection.")
                return
            # Picking a brief IS asking its question - same pipeline a
            # typed question gets, not a separate canned-answer path.
            _ask(from_number, brief["question"], background_tasks)
            return

        # button_reply is a tap on a free-form reply-buttons message (see
        # send_button_message) - distinct from both the template "button"
        # type above and a list's "list_reply".
        button_reply = interactive.get("button_reply")
        button_id = button_reply.get("id", "") if button_reply else ""

        if button_id == "create_group_chat":
            logger.info("create group chat tapped", extra={"from_number": from_number})
            _create_group_for_last_recommendation(from_number)
            return

        if button_id.startswith("social_yes:") or button_id.startswith("social_no:"):
            accepted = button_id.startswith("social_yes:")
            match_id = button_id.split(":", 1)[1]
            logger.info("social match response", extra={"from_number": from_number, "match_id": match_id, "accepted": accepted})
            _handle_social_response(from_number, match_id, accepted)
            return

    if message_type == "text":
        body = (message.get("text", {}).get("body") or "").strip()
        if not body:
            return

        # The WhatsApp "/" commands menu (see conversational_automation,
        # registered separately via the Graph API - not something set in
        # this codebase) is the closest thing WhatsApp has to an
        # always-accessible button: it's in the compose bar's "/" picker
        # regardless of how far back the original template message has
        # scrolled, unlike a message's own buttons which only live on
        # that one message. Tapping a registered command sends its text
        # back as an ordinary inbound text message, same as if the user
        # had typed it - so this is just string-matching that, not a
        # distinct message type.
        if body.lower() in ("/briefs", "briefs"):
            logger.info("briefs command used", extra={"from_number": from_number})
            _send_briefs_list(from_number)
            return

        logger.info("free-text query received", extra={"from_number": from_number, "body_preview": body[:80]})
        _route_text_message(from_number, body, background_tasks)
        return

    logger.info("ignoring unhandled message type", extra={"from_number": from_number, "message_type": message_type})
