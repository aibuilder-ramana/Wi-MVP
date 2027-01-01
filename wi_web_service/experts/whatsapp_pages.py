"""Wi Expert pages, opened from the expert card Wi sends on WhatsApp (demo).

  GET  /expert/{token}           chat: the user's question, the expert's
                                 digital twin answering it and any follow-ups,
                                 and a highlighted "Schedule a call" at the top
  GET  /expert/{token}/profile   the expert: consultations, why to trust them,
                                 certificates, LinkedIn summary, testimonials
  POST /expert/{token}/ask       one twin reply (expert_twin.py)
  POST /expert/{token}/book      book a consultation: pick a slot, mock payment; then
                                 wi-super-root confirms on WhatsApp and sets a
                                 reminder 15 minutes before
  GET  /expert/{token}/answer    old links: redirects to the chat

{token} is an ExpertRecommendation row (wi_super_root/demo/expert.py): 22
random characters, valid for 24 hours. The pages need no sign-in because
they are opened from WhatsApp; the token is the access check. Payment is a
demo: nothing is charged, no card details are asked for, and the card shown
is a fixed dummy. The chat lives in the browser and is sent back with each
message; nothing new is stored.
"""
import json
import logging
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any, Optional

import httpx
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import update

from wi_common.db.models import ExpertRecommendation, User
from wi_common.db.session import db_manager
from wi_common.experts import Expert, avatar_url, generated
from wi_common.experts.generated import for_record
from wi_common.experts.profiles import Profile
from wi_common.security.service_auth import service_headers
from wi_web_service.auth import rate_limit
from wi_web_service.config import get_settings
from wi_web_service.experts import whatsapp_twin as expert_twin

logger = logging.getLogger("wi_web_service.experts.whatsapp_pages")

router = APIRouter(prefix="/expert", tags=["expert"])

MAX_QUESTIONS_PER_LINK = 30          # twin replies per link (Postgres counter: holds across deploys)
_QUESTION_WINDOW_SECONDS = 30 * 24 * 3600   # longer than any link lives
EARLIEST_SLOT = timedelta(minutes=20)
LATEST_SLOT = timedelta(days=8)


async def _load(token: str) -> ExpertRecommendation | None:
    if not token or len(token) > 32:
        return None
    async with db_manager.session() as session:
        rec = await session.get(ExpertRecommendation, token)
    if rec is None or rec.expires_at < datetime.now(UTC) or for_record(rec) is None:
        return None
    return rec


async def _first_name(rec: ExpertRecommendation) -> str:
    """The asker's first name, shown over their messages ("" if unknown).
    First name only: the page opens from a link, without signing in."""
    try:
        async with db_manager.session() as session:
            user = await session.get(User, rec.user_id)
    except Exception:
        logger.warning("could not read the asker's name", exc_info=True)
        return ""
    name = (user.name or "").strip() if user is not None else ""
    return name.split()[0][:40] if name else ""


def _not_found() -> HTMLResponse:
    return HTMLResponse(render_not_found(), status_code=404)


def _gone() -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": "This link has expired."})


@router.get("/{token}", response_class=HTMLResponse, response_model=None)
async def chat_page(token: str) -> HTMLResponse:
    rec = await _load(token)
    found = for_record(rec) if rec else None
    if rec is None or found is None:
        return _not_found()
    return HTMLResponse(render_chat(rec, found[0], await _first_name(rec)))


@router.get("/{token}/answer", response_model=None)
async def old_answer_link(token: str) -> RedirectResponse:
    return RedirectResponse(f"/expert/{token}", status_code=307)


@router.get("/{token}/profile", response_class=HTMLResponse, response_model=None)
async def profile_page(token: str) -> HTMLResponse:
    rec = await _load(token)
    found = for_record(rec) if rec else None
    if rec is None or found is None:
        return _not_found()
    return HTMLResponse(render_profile(rec, *found))


class AskRequest(BaseModel):
    message: str = Field(min_length=1, max_length=expert_twin.MAX_MESSAGE_CHARS)
    history: list[expert_twin.ChatMessage] = Field(default_factory=list, max_length=60)


@router.post("/{token}/ask", response_model=None)
async def ask(token: str, body: AskRequest) -> JSONResponse | dict[str, Any]:
    rec = await _load(token)
    found = for_record(rec) if rec else None
    if rec is None or found is None:
        return _gone()
    expert, profile = found
    if not await rate_limit.check_and_increment(f"twin-link:{token}", MAX_QUESTIONS_PER_LINK, _QUESTION_WINDOW_SECONDS):
        return {"answer": f"That's all the questions this link allows. Book a consultation to keep going with {expert.first_name}.",
                "reply": None}
    if rec.expert_profile and not body.history and body.message == rec.question:
        stored = generated.parse(rec.expert_profile)    # written with the expert: instant, no model call
        return {"answer": expert.answer, "reply": stored.first_reply if stored else None}
    answer = await expert_twin.reply(expert, profile, body.history, body.message, user_id=rec.user_id)
    return {"answer": answer.text, "reply": answer.structured}


class BookRequest(BaseModel):
    slot_utc: datetime
    browser_tz: str | None = Field(default=None, max_length=64)


async def _mark_paid(token: str) -> bool:
    """Records the (mock) payment once. False if it was already paid, so a
    double tap doesn't send two confirmations."""
    async with db_manager.session() as session:
        result = await session.execute(
            update(ExpertRecommendation)
            .where(ExpertRecommendation.token == token, ExpertRecommendation.paid_at.is_(None))
            .values(paid_at=datetime.now(UTC))
        )
    return bool(getattr(result, "rowcount", 0))


async def _notify_booked(token: str, slot_utc: datetime, browser_tz: str | None) -> dict[str, Any]:
    """wi-super-root sends the WhatsApp confirmation and sets the reminder."""
    url = f"{get_settings().admin.super_root_url}/internal/expert-booked"
    payload = {"token": token, "slot_utc": slot_utc.isoformat(), "browser_tz": browser_tz}
    try:
        async with httpx.AsyncClient(timeout=20.0, headers=service_headers()) as client:
            response = await client.post(url, json=payload)
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data
    except (httpx.HTTPError, ValueError):
        logger.exception("expert booking notification failed")
        return {"sent": False, "reminder": False}


@router.post("/{token}/book", response_model=None)
async def book(token: str, body: BookRequest) -> JSONResponse | dict[str, object]:
    rec = await _load(token)
    if rec is None:
        return _gone()
    slot = body.slot_utc if body.slot_utc.tzinfo else body.slot_utc.replace(tzinfo=UTC)
    now = datetime.now(UTC)
    if not now + EARLIEST_SLOT <= slot <= now + LATEST_SLOT:
        return JSONResponse(status_code=422, content={"detail": "That time isn't available any more. Pick another."})
    if not await _mark_paid(token):
        return {"booked": True, "already": True, "sent": False, "reminder": False}
    notified = await _notify_booked(token, slot, body.browser_tz)
    return {"booked": True, "already": False, "sent": bool(notified.get("sent")),
            "reminder": bool(notified.get("reminder")), "when": notified.get("when")}


# ---------------------------------------------------------------- rendering

_STYLE = """
<link href="/static/fonts/fonts.css" rel="stylesheet">
<style>
  :root {
    --ink: #0f2436; --ink-2: #4b5a66; --muted: #8a949c; --line: rgba(15,36,54,.1);
    --bg: #f7f6f2; --card: #ffffff; --green: #5b8f13; --green-bg: #eef7ee; --amber: #b7791f;
    --violet: #6a4bc4; --violet-bg: #f1ecff; --accent: #1f8c3a; --accent-2: #25a244;
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; background: var(--bg); color: var(--ink); font-family: 'Poppins', system-ui, sans-serif;
    -webkit-font-smoothing: antialiased; }
  a { color: inherit; }
  .wrap { max-width: 680px; margin: 0 auto; padding: 0 16px; }
  .top { display: flex; align-items: center; justify-content: space-between; padding: 14px 0; }
  .brand { display: flex; align-items: center; gap: 8px; font-family: 'Source Serif 4', Georgia, serif;
    font-size: 20px; font-weight: 600; text-decoration: none; }
  .tag { font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--green);
    background: var(--green-bg); padding: 4px 10px; border-radius: 999px; }
  .avatar { width: 76px; height: 76px; border-radius: 50%; background: #e9eef3; flex: none; object-fit: cover; }
  .avatar.sm { width: 44px; height: 44px; }
  .avatar.xs { width: 30px; height: 30px; }
  h1 { font-family: 'Source Serif 4', Georgia, serif; font-size: 25px; line-height: 1.15; margin: 0; }
  .muted { color: var(--muted); }
  .stars { color: var(--amber); font-weight: 600; }
  .badge { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; font-weight: 600;
    color: var(--violet); background: var(--violet-bg); border-radius: 999px; padding: 3px 9px; }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; border: none;
    border-radius: 14px; padding: 13px 18px; font-family: inherit; font-size: 15px; font-weight: 600;
    cursor: pointer; text-decoration: none; transition: background .15s, transform .05s; }
  .btn:active { transform: scale(.99); }
  .btn.block { display: flex; width: 100%; }
  .btn-primary { background: var(--ink); color: #fff; }
  .btn-primary:hover { background: #1c3a55; }
  .btn-accent { background: var(--accent-2); color: #fff; box-shadow: 0 6px 18px rgba(37,162,68,.28); }
  .btn-accent:hover { background: var(--accent); }
  .btn-ghost { background: transparent; color: var(--ink); border: 1px solid rgba(15,36,54,.18); }
  .btn-ghost:hover { background: rgba(15,36,54,.04); }
  .btn[disabled] { opacity: .55; cursor: default; box-shadow: none; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 20px; padding: 20px; }
  .card + .card { margin-top: 12px; }

  /* sticky expert bar with the highlighted schedule button */
  .bar { position: sticky; top: 0; z-index: 5; background: var(--bg); padding-bottom: 10px; }
  .expert-bar { display: flex; align-items: center; gap: 12px; background: var(--card); border: 1px solid var(--line);
    border-radius: 18px; padding: 12px 14px; }
  .expert-bar .who { flex: 1; min-width: 0; text-decoration: none; }
  .expert-bar .name { font-weight: 600; font-size: 15px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .expert-bar .sub { font-size: 12.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .profile-link { flex: none; font-size: 13px; font-weight: 600; color: var(--ink); text-decoration: none;
    border: 1px solid rgba(15,36,54,.16); border-radius: 999px; padding: 7px 12px; }
  .schedule { margin-top: 10px; display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 18px;
    background: linear-gradient(120deg, #0f2436, #1d4a3a); color: #fff; }
  .schedule .txt { flex: 1; min-width: 0; }
  .schedule b { display: block; font-size: 14.5px; line-height: 1.3; }
  .schedule span { font-size: 12.5px; opacity: .8; }
  .schedule .btn { padding: 11px 16px; font-size: 14px; flex: none; }
  .schedule.done { background: var(--green-bg); color: var(--ink); }
  .pulse { animation: pulse 2.4s ease-in-out 3; }
  @keyframes pulse { 50% { box-shadow: 0 0 0 6px rgba(37,162,68,.18); } }

  /* chat */
  .thread { display: flex; flex-direction: column; gap: 14px; padding: 8px 0 150px; }
  .msg-user { align-self: flex-end; background: var(--ink); color: #fff; border-radius: 18px 18px 4px 18px;
    padding: 12px 16px; font-size: 14.5px; line-height: 1.5; max-width: 86%; white-space: pre-wrap; overflow-wrap: anywhere; }
  .msg-name { align-self: flex-end; display: flex; align-items: center; gap: 7px; font-size: 12.5px; font-weight: 600;
    color: var(--ink-2); margin-bottom: -8px; }
  .msg-name .initial { width: 24px; height: 24px; border-radius: 50%; background: var(--ink); color: #fff; font-size: 11.5px;
    display: inline-flex; align-items: center; justify-content: center; }
  .msg-twin { align-self: flex-start; display: flex; gap: 10px; max-width: 94%; }
  .bubble { background: var(--card); border: 1px solid var(--line); border-radius: 4px 18px 18px 18px; padding: 14px 16px;
    font-size: 15px; line-height: 1.6; min-width: 0; overflow-wrap: anywhere; }
  .bubble p { margin: 0 0 10px; } .bubble p:last-child, .bubble ul:last-child { margin-bottom: 0; }
  .bubble ul { margin: 0 0 10px; padding-left: 20px; } .bubble li { margin-bottom: 6px; }
  .typing { display: inline-flex; gap: 4px; padding: 4px 0; }
  .typing i { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); animation: dot 1.2s infinite; }
  .typing i:nth-child(2) { animation-delay: .15s; } .typing i:nth-child(3) { animation-delay: .3s; }
  @keyframes dot { 0%, 60%, 100% { opacity: .3; transform: none; } 30% { opacity: 1; transform: translateY(-3px); } }
  /* structured twin reply (wi_common/experts/reply.py) */
  .bubble.structured { padding: 16px 18px; }
  .bubble.fade { animation: fadein .35s ease-out; }
  @keyframes fadein { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
  .twin-head { display: flex; flex-direction: column; margin-bottom: 10px; }
  .twin-head b { font-size: 14px; }
  .twin-head span { font-size: 12px; color: var(--violet); font-weight: 500; }
  .lead { font-size: 15.5px; font-weight: 500; line-height: 1.55; margin: 0 0 14px; }
  .sec-title { font-size: 11.5px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); margin: 4px 0 8px; }
  ul.recs { list-style: none; padding: 0; margin: 0 0 14px; display: grid; gap: 10px; }
  ul.recs li { border-left: 3px solid var(--accent-2); background: var(--bg); border-radius: 0 12px 12px 0; padding: 10px 12px; }
  ul.recs b { display: block; font-size: 14.5px; margin-bottom: 2px; }
  ul.recs span { display: block; font-size: 14px; line-height: 1.5; color: var(--ink-2); }
  .next { background: var(--violet-bg); border-radius: 14px; padding: 12px 14px; margin: 0 0 12px; }
  .next-h { font-weight: 700; font-size: 14px; color: var(--violet); margin-bottom: 4px; }
  .next p { margin: 0 0 6px; font-size: 14px; line-height: 1.5; }
  .next .q { font-weight: 600; color: var(--ink); }
  .opts, .suggest { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  .suggest { margin: -4px 0 0 40px; }
  .chip-btn { font-family: inherit; font-size: 13px; font-weight: 500; border: 1px solid rgba(15,36,54,.18); background: #fff;
    color: var(--ink); border-radius: 999px; padding: 7px 13px; cursor: pointer; }
  .chip-btn:hover { background: var(--bg); }
  .opts .chip-btn { border-color: rgba(106,75,196,.35); color: var(--violet); }
  .sources { font-size: 12px; color: var(--muted); margin: 0 0 10px; line-height: 1.6; }
  .sources a { color: var(--ink-2); font-weight: 500; }
  .inline-cta { display: block; width: 100%; text-align: left; font-family: inherit; font-size: 14px; font-weight: 600;
    color: var(--accent); background: var(--green-bg); border: none; border-radius: 12px; padding: 11px 14px; cursor: pointer; }
  .inline-cta[disabled] { opacity: .5; cursor: default; }
  /* header card: the expert + the consultation strip */
  .xcard { background: var(--card); border: 1px solid var(--line); border-radius: 20px; overflow: hidden;
    box-shadow: 0 8px 24px rgba(15,36,54,.07); }
  .xtop { display: flex; align-items: center; gap: 12px; padding: 14px 14px 12px; }
  .ava-link { flex: none; line-height: 0; }
  .xtop .who { flex: 1; min-width: 0; text-decoration: none; }
  .xtop .name { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-weight: 600; font-size: 15.5px; }
  .xtop .role { font-size: 13px; color: var(--ink-2); margin-top: 1px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .xtop .trust { font-size: 12px; color: var(--muted); margin-top: 3px; display: flex; gap: 4px; align-items: center; flex-wrap: wrap; }
  .xtop .trust .dim { color: var(--muted); }
  .xtop .sep { opacity: .6; }
  .profile-link { flex: none; font-size: 12.5px; font-weight: 600; color: var(--ink-2); text-decoration: none;
    border: 1px solid rgba(15,36,54,.14); border-radius: 999px; padding: 6px 11px; align-self: flex-start; }
  .profile-link:hover { background: var(--bg); color: var(--ink); }
  .xcard .schedule { margin: 0; border-radius: 0; padding: 12px 14px; gap: 12px; }
  .xcard .schedule .cam { width: 36px; height: 36px; border-radius: 10px; background: rgba(255,255,255,.1); flex: none;
    display: flex; align-items: center; justify-content: center; font-size: 17px; }
  .xcard .schedule b { font-size: 14.5px; font-weight: 600; }
  .xcard .schedule em { font-style: normal; color: #9fe39b; font-weight: 700; }
  .xcard .schedule .dot { opacity: .5; font-weight: 400; }
  .xcard .schedule .btn { padding: 10px 16px; font-size: 14px; border-radius: 12px; }
  .xcard .schedule.done { background: var(--green-bg); }
  .xcard .schedule .cam { color: #cfe9d8; }
  .xcard .schedule .short { display: none; }
  .xtop .trust { flex-wrap: nowrap; white-space: nowrap; }
  @media (max-width: 480px) {
    .xcard .schedule .cam, .xtop .reviews { display: none; }
    .xcard .schedule .long { display: none; }
    .xcard .schedule .short { display: inline; }
    .xcard .schedule .btn { padding: 10px 13px; font-size: 13.5px; }
    .xtop { gap: 10px; padding: 12px; }
    .xtop .name { font-size: 15px; flex-wrap: nowrap; }
    .xtop .name > span:first-child { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
    .xtop .badge { font-size: 10.5px; padding: 2px 7px; flex: none; }
    .profile-link { font-size: 12px; padding: 5px 9px; }
  }
  @media (max-width: 380px) {
    .profile-link .lbl { display: none; }
    .profile-link { font-size: 15px; padding: 3px 11px; }
  }
  .schedule small { display: block; font-size: 11px; letter-spacing: .06em; text-transform: uppercase; opacity: .75; }
  .disclaimer { font-size: 11.5px; line-height: 1.5; color: var(--muted); text-align: center; padding: 0 12px; }
  .composer { position: fixed; left: 0; right: 0; bottom: 0; background: linear-gradient(transparent, var(--bg) 30%); padding: 18px 0 16px; }
  .composer form { display: flex; gap: 8px; align-items: flex-end; background: var(--card); border: 1px solid rgba(15,36,54,.16);
    border-radius: 20px; padding: 8px 8px 8px 16px; box-shadow: 0 6px 24px rgba(15,36,54,.08); }
  .composer textarea { flex: 1; border: none; outline: none; resize: none; font-family: inherit; font-size: 15px;
    line-height: 1.45; max-height: 120px; padding: 7px 0; background: transparent; color: var(--ink); min-width: 0; }
  .send { width: 40px; height: 40px; border-radius: 50%; border: none; background: var(--ink); color: #fff; cursor: pointer;
    flex: none; font-size: 18px; display: flex; align-items: center; justify-content: center; }
  .send[disabled] { opacity: .35; cursor: default; }

  /* profile */
  .hero { display: flex; gap: 16px; align-items: center; }
  .title { font-size: 14px; color: var(--ink-2); margin-top: 3px; }
  .meta { font-size: 12.5px; color: var(--muted); margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px 12px; }
  .stats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 18px; }
  @media (min-width: 520px) { .stats { grid-template-columns: repeat(4, 1fr); } }
  .stat { background: var(--bg); border-radius: 14px; padding: 12px 6px; text-align: center; min-width: 0; }
  .stat b { display: block; font-size: 17px; }
  .stat span { font-size: 11px; color: var(--muted); }
  .why { background: var(--green-bg); border-radius: 16px; padding: 14px 16px; margin-top: 16px; }
  .label { font-size: 11px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--muted); margin: 0 0 10px; }
  .why .label { color: var(--green); margin-bottom: 4px; }
  .why p { margin: 0; font-size: 15px; line-height: 1.5; }
  ul.ticks { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
  ul.ticks li { display: flex; gap: 10px; font-size: 14.5px; line-height: 1.45; }
  ul.ticks li::before { content: "\\2713"; color: var(--green); font-weight: 700; flex: none; }
  .cert { display: flex; gap: 12px; align-items: flex-start; padding: 12px 0; border-top: 1px solid var(--line); }
  .cert:first-of-type { border-top: none; padding-top: 0; }
  .seal { width: 38px; height: 38px; border-radius: 10px; background: #fdf6e7; color: var(--amber); display: flex;
    align-items: center; justify-content: center; font-size: 18px; flex: none; }
  .cert b { font-size: 14.5px; display: block; } .cert span { font-size: 12.5px; color: var(--muted); }
  .verified { font-size: 11px; font-weight: 600; color: var(--green); margin-left: 4px; white-space: nowrap; }
  .li { display: flex; gap: 12px; align-items: center; }
  .li-logo { width: 40px; height: 40px; border-radius: 8px; background: #0a66c2; color: #fff; font-weight: 700;
    display: flex; align-items: center; justify-content: center; font-size: 18px; flex: none; }
  .li b { font-size: 14.5px; display: block; } .li p { margin: 2px 0 0; font-size: 13px; color: var(--ink-2); line-height: 1.4; }
  .li-meta { display: flex; gap: 14px; flex-wrap: wrap; font-size: 12.5px; color: var(--muted); margin-top: 12px; }
  .quote { padding: 14px 0; border-top: 1px solid var(--line); }
  .quote:first-of-type { border-top: none; padding-top: 0; }
  .quote p { margin: 6px 0 0; font-size: 14.5px; line-height: 1.55; }
  .quote .by { font-size: 12.5px; color: var(--muted); }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip { font-size: 12.5px; border: 1px solid var(--line); border-radius: 999px; padding: 5px 12px; color: var(--ink-2); background: #fff; }
  .bio { font-size: 14.5px; line-height: 1.6; color: var(--ink-2); margin: 0; }
  .footer-actions { position: fixed; left: 0; right: 0; bottom: 0; background: linear-gradient(transparent, var(--bg) 30%); padding: 18px 0 16px; }
  .footer-actions .wrap { display: grid; grid-template-columns: 1fr 1.3fr; gap: 10px; }
  .back { font-size: 13px; color: var(--ink-2); text-decoration: none; display: inline-flex; gap: 6px; margin: 4px 0 12px; }

  /* booking sheet */
  .sheet-bg { position: fixed; inset: 0; background: rgba(15,36,54,.45); display: none; align-items: flex-end;
    justify-content: center; z-index: 20; }
  .sheet-bg.open { display: flex; }
  .sheet { background: #fff; width: 100%; max-width: 520px; max-height: 92vh; overflow-y: auto; border-radius: 22px 22px 0 0;
    padding: 22px 20px 26px; animation: up .22s ease-out; }
  @media (min-width: 600px) { .sheet-bg { align-items: center; } .sheet { border-radius: 22px; } }
  @keyframes up { from { transform: translateY(30px); opacity: 0; } to { transform: none; opacity: 1; } }
  .sheet h3 { font-family: 'Source Serif 4', Georgia, serif; font-size: 21px; margin: 0 0 4px; }
  .sheet .sub { font-size: 13.5px; color: var(--ink-2); margin: 0 0 16px; }
  .steps { display: flex; gap: 6px; margin-bottom: 16px; }
  .steps i { flex: 1; height: 4px; border-radius: 4px; background: var(--line); }
  .steps i.on { background: var(--accent-2); }
  .day { font-size: 12px; font-weight: 600; color: var(--muted); margin: 14px 0 8px; text-transform: uppercase; letter-spacing: .05em; }
  .day:first-of-type { margin-top: 0; }
  .slots { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .slot { border: 1px solid rgba(15,36,54,.18); background: #fff; border-radius: 12px; padding: 10px 4px; font-family: inherit;
    font-size: 14px; font-weight: 500; cursor: pointer; color: var(--ink); }
  .slot.soon { border-color: var(--accent-2); color: var(--accent); }
  .slot[aria-pressed="true"] { background: var(--ink); color: #fff; border-color: var(--ink); }
  .paycard { border-radius: 16px; padding: 18px; color: #fff; background: linear-gradient(135deg, #1d3557, #3a5a80);
    margin-bottom: 14px; font-size: 14px; }
  .paycard .row { display: flex; justify-content: space-between; align-items: center; }
  .paycard .num { font-size: 18px; letter-spacing: .12em; margin: 22px 0 12px; font-family: ui-monospace, monospace; }
  .paycard small { opacity: .7; font-size: 11px; display: block; }
  .line-item { display: flex; justify-content: space-between; font-size: 14.5px; padding: 9px 0; border-bottom: 1px solid var(--line); }
  .line-item.total { font-weight: 700; border-bottom: none; }
  .demo-note { font-size: 12px; color: var(--amber); background: #fdf6e7; border-radius: 10px; padding: 8px 12px; margin: 10px 0 14px; }
  .sheet .actions { display: grid; gap: 10px; margin-top: 16px; }
  .done { text-align: center; }
  .tick { width: 58px; height: 58px; border-radius: 50%; background: var(--green-bg); color: var(--green);
    display: flex; align-items: center; justify-content: center; font-size: 28px; margin: 4px auto 12px; }
  .when { font-size: 16px; font-weight: 600; margin: 4px 0 10px; }
  .wa { display: flex; gap: 10px; align-items: flex-start; text-align: left; background: var(--green-bg); border-radius: 14px;
    padding: 12px 14px; font-size: 13.5px; line-height: 1.45; margin-top: 12px; }
  .spinner { width: 34px; height: 34px; border: 3px solid var(--line); border-top-color: var(--accent-2); border-radius: 50%;
    margin: 18px auto; animation: spin .8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .err { color: #a33; font-size: 13px; margin-top: 10px; display: none; }
  .center { min-height: 70vh; display: flex; align-items: center; justify-content: center; text-align: center; }
  @media (prefers-reduced-motion: reduce) { .sheet, .pulse, .typing i, .spinner { animation: none; } }
</style>
"""


def _page(title: str, body: str, script: str = "") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{_STYLE}
</head>
<body>
{body}
{script}
</body>
</html>"""


def _top() -> str:
    return """<div class="top">
  <a class="brand" href="/"><img src="/static/wi-logo.png" alt="" width="26" height="26"> Wi</a>
  <span class="tag">Wi Expert</span>
</div>"""


def _config(rec: ExpertRecommendation, expert: Expert, **extra: Any) -> str:
    """Page data for the scripts, as JSON that can't close its own tag."""
    data = {"token": rec.token, "first": expert.first_name, "name": expert.name, "title": expert.title,
            "question": rec.question,
            "price": expert.price, "paid": rec.paid_at is not None, **extra}
    raw = json.dumps(data).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'<script type="application/json" id="cfg">{raw}</script>'


def consultation_label(expert: Expert) -> str:
    """ "30-min call" -> "30-minute consultation"."""
    minutes = "".join(c for c in expert.price_unit.split("-")[0] if c.isdigit())
    return f"{minutes}-minute consultation" if minutes else "Consultation"


def _schedule_banner(expert: Expert, paid: bool) -> str:
    first = escape(expert.first_name)
    if paid:
        return f"""<div class="schedule done" id="schedule">
  <div class="txt"><b>&#10003; Consultation booked with {first}</b><span>Details are on WhatsApp.</span></div>
</div>"""
    return f"""<div class="schedule" id="schedule">
  <div class="cam" aria-hidden="true"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="6" width="14" height="12" rx="2"/>
    <path d="M16 10l6-3v10l-6-3z"/></svg></div>
  <div class="txt"><small>Talk to {first} live</small>
    <b><span class="long">{escape(consultation_label(expert))}</span><span class="short">{escape(expert.price_unit)}</span>
    <span class="dot">&middot;</span> <em>{escape(expert.price)}</em></b></div>
  <button class="btn btn-accent pulse" type="button" data-open-booking>Book consultation</button>
</div>"""


def _booking_sheet(expert: Expert) -> str:
    first = escape(expert.first_name)
    price = expert.price
    unit = expert.price_unit[0].upper() + expert.price_unit[1:]
    return f"""
<div class="sheet-bg" id="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title">
  <div class="sheet">
    <div class="steps"><i class="on" data-step="1"></i><i data-step="2"></i><i data-step="3"></i></div>

    <div data-pane="slot">
      <h3 id="sheet-title">Pick a time with {first}</h3>
      <p class="sub">{escape(unit)} with {first} personally &middot; video call &middot; times in your time zone</p>
      <div id="slots"></div>
      <div class="actions">
        <button class="btn btn-primary block" type="button" id="to-pay" disabled>Continue</button>
        <button class="btn btn-ghost block" type="button" data-close>Not now</button>
      </div>
    </div>

    <div data-pane="pay" hidden>
      <h3>Confirm and pay</h3>
      <p class="sub" id="pay-when"></p>
      <div class="paycard" aria-label="Demo card ending 4242">
        <div class="row"><span>Demo card</span><b>VISA</b></div>
        <div class="num">&bull;&bull;&bull;&bull; &bull;&bull;&bull;&bull; &bull;&bull;&bull;&bull; 4242</div>
        <div class="row"><span><small>Card holder</small>Wi Demo</span><span><small>Expires</small>12/29</span></div>
      </div>
      <div class="line-item"><span>{escape(unit)} with {escape(expert.name)}</span><span>{price}</span></div>
      <div class="line-item"><span>Wi service fee</span><span>$0</span></div>
      <div class="line-item total"><span>Total</span><span>{price}</span></div>
      <div class="demo-note">Demo checkout: this card is not real and you won't be charged.</div>
      <div class="actions">
        <button class="btn btn-accent block" type="button" id="pay">Pay {price}</button>
        <button class="btn btn-ghost block" type="button" id="back-to-slots">Change time</button>
      </div>
      <div class="err" id="pay-err"></div>
    </div>

    <div data-pane="processing" hidden class="done">
      <div class="spinner" role="status" aria-label="Processing payment"></div>
      <p class="sub">Processing payment&hellip;</p>
    </div>

    <div data-pane="done" hidden class="done">
      <div class="tick">&#10003;</div>
      <h3>You're booked with {first}</h3>
      <div class="when" id="done-when"></div>
      <div class="wa" id="done-wa"><span>&#128172;</span><span id="done-wa-text"></span></div>
      <div class="actions">
        <button class="btn btn-primary block" type="button" data-close>Done</button>
      </div>
    </div>
  </div>
</div>"""


_BOOKING_SCRIPT = """
<script>
(function () {
  var cfg = JSON.parse(document.getElementById('cfg').textContent);
  var sheet = document.getElementById('sheet');
  var chosen = null;
  function pane(name, step) {
    sheet.querySelectorAll('[data-pane]').forEach(function (p) { p.hidden = p.dataset.pane !== name; });
    sheet.querySelectorAll('[data-step]').forEach(function (s) { s.classList.toggle('on', Number(s.dataset.step) <= step); });
  }
  function open() { if (cfg.paid) return; pane('slot', 1); sheet.classList.add('open'); }
  function close() { sheet.classList.remove('open'); }
  document.addEventListener('click', function (e) {
    var t = e.target.closest ? e.target.closest('[data-open-booking]') : null;
    if (t && !t.disabled) open();
  });
  sheet.querySelectorAll('[data-close]').forEach(function (b) { b.addEventListener('click', close); });
  sheet.addEventListener('click', function (e) { if (e.target === sheet) close(); });

  function label(d) { return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); }
  function dayLabel(d, i) {
    if (i === 0) return 'Today';
    if (i === 1) return 'Tomorrow';
    return d.toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' });
  }
  function slots() {
    var now = new Date(), out = [];
    var soon = new Date(now.getTime() + 30 * 60000);
    soon.setMinutes(Math.ceil(soon.getMinutes() / 15) * 15, 0, 0);
    out.push({ day: 0, at: soon, soon: true });
    var hours = [[10, 0], [12, 30], [15, 0], [17, 30], [19, 0]];
    for (var day = 0; day < 4; day++) {
      hours.forEach(function (h) {
        var d = new Date(now); d.setDate(now.getDate() + day); d.setHours(h[0], h[1], 0, 0);
        if (d.getTime() - now.getTime() > 60 * 60000 && Math.abs(d - soon) > 30 * 60000) out.push({ day: day, at: d });
      });
    }
    return out;
  }
  function renderSlots() {
    var box = document.getElementById('slots'); box.textContent = '';
    var byDay = {};
    slots().forEach(function (s) { (byDay[s.day] = byDay[s.day] || []).push(s); });
    Object.keys(byDay).slice(0, 3).forEach(function (k) {
      var list = byDay[k];
      var h = document.createElement('div'); h.className = 'day'; h.textContent = dayLabel(list[0].at, Number(k));
      var grid = document.createElement('div'); grid.className = 'slots';
      list.forEach(function (s) {
        var b = document.createElement('button'); b.type = 'button'; b.className = 'slot' + (s.soon ? ' soon' : '');
        b.textContent = s.soon ? 'In 30 min' : label(s.at);
        b.title = s.at.toString();
        b.setAttribute('aria-pressed', 'false');
        b.addEventListener('click', function () {
          box.querySelectorAll('.slot').forEach(function (o) { o.setAttribute('aria-pressed', 'false'); });
          b.setAttribute('aria-pressed', 'true'); chosen = s.at;
          document.getElementById('to-pay').disabled = false;
        });
        grid.appendChild(b);
      });
      box.appendChild(h); box.appendChild(grid);
    });
  }
  function whenText(d) {
    return d.toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' }) + ' at ' + label(d);
  }
  renderSlots();
  document.getElementById('to-pay').addEventListener('click', function () {
    if (!chosen) return;
    document.getElementById('pay-when').textContent = whenText(chosen);
    document.getElementById('pay-err').style.display = 'none';
    pane('pay', 2);
  });
  document.getElementById('back-to-slots').addEventListener('click', function () { pane('slot', 1); });
  document.getElementById('pay').addEventListener('click', function () {
    pane('processing', 3);
    var tz = null; try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone; } catch (e) {}
    var started = Date.now();
    fetch('/expert/' + encodeURIComponent(cfg.token) + '/book', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ slot_utc: chosen.toISOString(), browser_tz: tz })
    }).then(function (r) {
      return r.json().then(function (data) { if (!r.ok) throw new Error(data.detail || 'failed'); return data; });
    }).then(function (data) {
      setTimeout(function () {
        cfg.paid = true;
        document.getElementById('done-when').textContent = whenText(chosen);
        document.getElementById('done-wa-text').textContent = data.sent
          ? 'Confirmation sent to your WhatsApp.' + (data.reminder ? " Wi will remind you there 15 minutes before the call." : '')
          : (data.already ? 'This call was already booked - the details are on WhatsApp.' : 'Booked. Your confirmation is on its way to WhatsApp.');
        pane('done', 3);
        var banner = document.getElementById('schedule');
        if (banner) {
          banner.className = 'schedule done';
          banner.innerHTML = '<div class="txt"><b>&#10003; Consultation booked</b><span></span></div>';
          banner.querySelector('span').textContent = whenText(chosen);
        }
        document.querySelectorAll('[data-open-booking]').forEach(function (b) { b.disabled = true; });
      }, Math.max(0, 1200 - (Date.now() - started)));
    }).catch(function (e) {
      pane('pay', 2);
      var err = document.getElementById('pay-err');
      err.textContent = (e && e.message && e.message !== 'failed') ? e.message : 'Something went wrong. Please try again.';
      err.style.display = 'block';
    });
  });
  // "Book a consultation" on Wi's card in Claude or ChatGPT links here with ?book=1.
  if (new URLSearchParams(window.location.search).get('book') === '1') open();
})();
</script>
"""


def _expert_header(rec: ExpertRecommendation, expert: Expert) -> str:
    """One card: who the expert is (with the trust signals) on top, the
    live consultation and its price in a strip below."""
    profile = f"/expert/{escape(rec.token)}/profile"
    return f"""<div class="xcard">
  <div class="xtop">
    <a href="{profile}" class="ava-link"><img class="avatar sm" src="{escape(avatar_url(expert))}" alt=""></a>
    <a class="who" href="{profile}">
      <div class="name"><span>{escape(expert.name)}</span> <span class="badge">&#10022; Digital twin</span></div>
      <div class="role">{escape(expert.title)}</div>
      <div class="trust"><span class="stars">&#9733; {expert.rating}</span><span class="dim reviews">({expert.reviews:,})</span>
        <span class="sep">&middot;</span><span>{expert.sessions:,} consultations</span></div>
    </a>
    <a class="profile-link" href="{profile}" aria-label="{escape(expert.first_name)}'s profile"><span class="lbl">Profile </span><span aria-hidden="true">&rsaquo;</span></a>
  </div>
  {_schedule_banner(expert, rec.paid_at is not None)}
</div>"""


_CHAT_SCRIPT = r"""
<script>
(function () {
  var cfg = JSON.parse(document.getElementById('cfg').textContent);
  var thread = document.getElementById('thread');
  var form = document.getElementById('composer');
  var input = document.getElementById('message');
  var send = document.getElementById('send');
  var key = 'wi-expert-chat-' + cfg.token;
  var history = [];
  var busy = false;
  try { history = JSON.parse(sessionStorage.getItem(key) || '[]') || []; } catch (e) { history = []; }

  function save() { try { sessionStorage.setItem(key, JSON.stringify(history)); } catch (e) {} }
  function scroll() { window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' }); }
  function format(el, text) {
    // Paragraphs, with each run of "- " lines as a list (escaped: text nodes only).
    el.textContent = '';
    var para = null, list = null;
    text.trim().split('\n').forEach(function (raw) {
      var line = raw.trim();
      if (!line) { para = null; list = null; return; }
      if (/^[-*\u2022] /.test(line)) {
        if (!list) { list = document.createElement('ul'); el.appendChild(list); para = null; }
        var li = document.createElement('li'); li.textContent = line.slice(2); list.appendChild(li);
      } else {
        if (!para) { para = document.createElement('p'); el.appendChild(para); list = null; }
        else { para.appendChild(document.createElement('br')); }
        para.appendChild(document.createTextNode(line));
      }
    });
  }
  function userMsg(text) {
    // The asker's name over each run of their messages, as chat apps do.
    var last = thread.lastElementChild;
    if (!last || !last.classList.contains('msg-user')) {
      var who = document.createElement('div'); who.className = 'msg-name';
      var initial = document.createElement('span'); initial.className = 'initial';
      initial.textContent = (cfg.asker || 'You').charAt(0).toUpperCase();
      who.appendChild(document.createTextNode(cfg.asker || 'You')); who.appendChild(initial);
      thread.appendChild(who);
    }
    var d = document.createElement('div'); d.className = 'msg-user'; d.textContent = text; thread.appendChild(d);
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e;
  }
  function twinMsg() {
    var row = el('div', 'msg-twin');
    var img = el('img', 'avatar xs'); img.alt = ''; img.src = cfg.avatar;
    var b = el('div', 'bubble');
    b.innerHTML = '<span class="typing" aria-label="typing"><i></i><i></i><i></i></span>';
    row.appendChild(img); row.appendChild(b); thread.appendChild(row);
    return b;
  }
  function chips(list, cls) {
    var box = el('div', cls);
    list.forEach(function (text) {
      var c = el('button', 'chip-btn', text); c.type = 'button';
      c.addEventListener('click', function () { ask(text, true); });
      box.appendChild(c);
    });
    return box;
  }
  function render(bubble, r, latest) {
    // A structured reply (wi_common/experts/reply.py): summary, recommendations,
    // next step, sources, booking. Text nodes only.
    bubble.textContent = ''; bubble.classList.add('structured');
    var head = el('div', 'twin-head');
    head.appendChild(el('b', null, cfg.name));
    head.appendChild(el('span', null, 'Digital twin · ' + cfg.title));
    bubble.appendChild(head);
    bubble.appendChild(el('p', 'lead', r.summary));
    if (r.points && r.points.length) {
      bubble.appendChild(el('div', 'sec-title', r.points_title || 'Key recommendations'));
      var ul = el('ul', 'recs');
      r.points.forEach(function (p) {
        var li = el('li'); li.appendChild(el('b', null, p.title)); li.appendChild(el('span', null, p.detail)); ul.appendChild(li);
      });
      bubble.appendChild(ul);
    }
    var step = r.next_step || {};
    if (step.text || step.question) {
      var next = el('div', 'next');
      if (step.heading) next.appendChild(el('div', 'next-h', step.heading));
      if (step.text) next.appendChild(el('p', null, step.text));
      if (step.question) next.appendChild(el('p', 'q', step.question));
      if (latest && step.options && step.options.length) next.appendChild(chips(step.options, 'opts'));
      bubble.appendChild(next);
    }
    if (r.sources && r.sources.length) {
      var src = el('div', 'sources'); src.appendChild(el('span', null, 'Based on: '));
      r.sources.forEach(function (s, i) {
        if (!/^https:\/\//.test(s.url)) return;
        var a = el('a', null, s.label); a.href = s.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
        if (i) src.appendChild(document.createTextNode(' · '));
        src.appendChild(a);
      });
      bubble.appendChild(src);
    }
    if (r.booking && !cfg.paid) {
      // Shown when the twin says the question needs the expert personally;
      // the label is fixed - the user is already in a discussion with the twin.
      var cta = el('button', 'inline-cta', 'Book a virtual consultation with ' + cfg.first + ' →');
      cta.type = 'button'; cta.setAttribute('data-open-booking', '');
      bubble.appendChild(cta);
    }
    if (latest && r.suggestions && r.suggestions.length) {
      bubble.parentNode.parentNode.insertBefore(chips(r.suggestions, 'suggest'), bubble.parentNode.nextSibling);
    }
  }
  function clearChoices() {
    thread.querySelectorAll('.suggest, .opts').forEach(function (n) { n.remove(); });
  }
  function show(bubble, data, done) {
    if (data.reply) { render(bubble, data.reply, true); bubble.classList.add('fade'); done(); return; }
    reveal(bubble, data.answer, done);
  }
  function reveal(el, text, done) {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) { format(el, text); done(); return; }
    var words = text.split(/(\s+)/), i = 0;
    (function step() {
      i = Math.min(words.length, i + 4);
      format(el, words.slice(0, i).join(''));
      if (i < words.length) { setTimeout(step, 24); } else { done(); }
    })();
  }
  function ask(message, showUser) {
    if (busy) return;
    busy = true; send.disabled = true; clearChoices();
    if (showUser) userMsg(message);
    var bubble = twinMsg(); scroll();
    var earlier = history.map(function (m) { return { role: m.role, text: m.text }; });
    fetch('/expert/' + encodeURIComponent(cfg.token) + '/ask', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: message, history: earlier })
    }).then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
      .then(function (data) {
        history.push({ role: 'user', text: message }, { role: 'twin', text: data.answer, reply: data.reply || null }); save();
        show(bubble, data, function () { busy = false; send.disabled = !input.value.trim(); scroll(); });
      })
      .catch(function () {
        bubble.textContent = 'Sorry - that didn\'t go through. Try again.';
        busy = false; send.disabled = !input.value.trim();
      });
  }

  // The question, then anything already said in this tab.
  cfg.question.split('\n').forEach(function (line) { if (line.trim()) userMsg(line.trim()); });
  if (history.length) {
    history.forEach(function (m, i) {
      if (i === 0) return;  // the first question is already shown
      if (m.role === 'user') { userMsg(m.text); return; }
      var b = twinMsg();
      if (m.reply) { render(b, m.reply, i === history.length - 1); } else { format(b, m.text); }
    });
  } else {
    ask(cfg.question, false);
  }

  input.addEventListener('input', function () {
    input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 120) + 'px';
    send.disabled = busy || !input.value.trim();
  });
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.submit(); }
  });
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text || busy) return;
    input.value = ''; input.style.height = 'auto';
    ask(text, true);
  });
})();
</script>
"""


def render_chat(rec: ExpertRecommendation, expert: Expert, asker: str = "") -> str:
    first = escape(expert.first_name)
    body = f"""
<div class="wrap">{_top()}</div>
<div class="bar"><div class="wrap">
  {_expert_header(rec, expert)}
</div></div>
<div class="wrap">
  <div class="thread" id="thread" aria-live="polite"></div>
  <p class="disclaimer">Free answers from {first}'s digital twin, an AI built from {first}'s own advice - general
  information, not professional advice for your situation. A consultation is a live call with {first} personally.</p>
</div>
<div class="composer"><div class="wrap">
  <form id="composer" autocomplete="off">
    <textarea id="message" rows="1" maxlength="{expert_twin.MAX_MESSAGE_CHARS}" placeholder="Ask {first} a follow-up&hellip;" aria-label="Your message"></textarea>
    <button class="send" id="send" type="submit" disabled aria-label="Send">&#10148;</button>
  </form>
</div></div>
{_booking_sheet(expert)}
{_config(rec, expert, avatar=avatar_url(expert), asker=asker)}
"""
    return _page(f"Ask {expert.name} on Wi", body, _CHAT_SCRIPT + _BOOKING_SCRIPT)


def _profile_sections(expert: Expert, profile: Profile | None) -> str:
    first = escape(expert.first_name)
    if profile is None:
        return ""
    trust = "".join(f"<li>{escape(t)}</li>" for t in profile.why_trust)
    certs = "".join(
        f"""<div class="cert"><div class="seal">&#127942;</div><div><b>{escape(c.name)}<span class="verified">&#10003; Verified</span></b>
        <span>{escape(c.issuer)} &middot; {c.year}</span></div></div>"""
        for c in profile.certificates
    )
    quotes = "".join(
        f"""<div class="quote"><div class="stars">{'&#9733;' * t.rating}</div><p>&ldquo;{escape(t.text)}&rdquo;</p>
        <div class="by">{escape(t.author)} &middot; {escape(t.context)}</div></div>"""
        for t in profile.testimonials
    )
    li = profile.linkedin
    return f"""
<div class="card"><p class="label">Why you can trust {first}</p><ul class="ticks">{trust}</ul></div>
<div class="card"><p class="label">Certificates</p>{certs}</div>
<div class="card">
  <p class="label">LinkedIn</p>
  <div class="li"><div class="li-logo">in</div><div><b>{escape(expert.name)}</b><p>{escape(li.headline)}</p></div></div>
  <div class="li-meta"><span>{escape(li.connections)} connections</span><span>{li.recommendations} recommendations</span><span class="verified">&#10003; Verified by Wi</span></div>
</div>
<div class="card"><p class="label">What clients say</p>{quotes}</div>
<div class="card"><p class="label">Languages</p><div class="chips">{''.join(f'<span class="chip">{escape(x)}</span>' for x in profile.languages)}</div></div>"""


def render_profile(rec: ExpertRecommendation, expert: Expert, profile: Profile | None) -> str:
    first = escape(expert.first_name)
    reason = rec.reason or f"{expert.title} with {expert.years} years of experience in exactly this."
    repeat = f"{profile.repeat_clients}%" if profile else "-"
    reply_time = escape(profile.response_time.replace("within ", "< ")) if profile else "-"
    paid = rec.paid_at is not None
    schedule = ('<button class="btn btn-accent block" type="button" disabled>&#10003; Call booked</button>' if paid else
                f'<button class="btn btn-accent block" type="button" data-open-booking>Schedule &middot; {escape(expert.price)}</button>')
    body = f"""
<div class="wrap" style="padding-bottom:120px">
  {_top()}
  <a class="back" href="/expert/{escape(rec.token)}">&larr; Back to the chat</a>
  <div class="card">
    <div class="hero">
      <img class="avatar" src="{escape(avatar_url(expert))}" alt="">
      <div>
        <h1>{escape(expert.name)}</h1>
        <div class="title">{escape(expert.title)}</div>
        <div class="meta"><span class="stars">&#9733; {expert.rating}</span><span>{expert.reviews} reviews</span><span>{escape(expert.location)}</span></div>
      </div>
    </div>
    <div class="stats">
      <div class="stat"><b>{expert.sessions:,}</b><span>consultations</span></div>
      <div class="stat"><b>{expert.years} yrs</b><span>experience</span></div>
      <div class="stat"><b>{repeat}</b><span>book again</span></div>
      <div class="stat"><b>{reply_time}</b><span>reply time</span></div>
    </div>
    <div class="why"><p class="label">Why Wi recommends {first}</p><p>{escape(reason)}</p></div>
  </div>
  <div class="card"><p class="label">About</p><p class="bio">{escape(expert.bio)}</p></div>
  {_profile_sections(expert, profile)}
  <div class="card"><p class="label">Specialties</p><div class="chips">{''.join(f'<span class="chip">{escape(s)}</span>' for s in expert.specialties)}</div></div>
  <div class="card"><p class="label">Credentials</p><ul class="ticks">{''.join(f'<li>{escape(c)}</li>' for c in expert.credentials)}</ul></div>
  <p class="disclaimer" style="margin-top:14px">Wi Expert is a demo: {first} and these details are illustrative.</p>
</div>
<div class="footer-actions"><div class="wrap">
  <a class="btn btn-ghost block" href="/expert/{escape(rec.token)}">Ask {first}</a>
  {schedule}
</div></div>
{_booking_sheet(expert)}
{_config(rec, expert)}
"""
    return _page(f"{expert.name} on Wi", body, _BOOKING_SCRIPT)


def render_not_found() -> str:
    body = f"""<div class="wrap">{_top()}
<div class="center"><div>
  <h1>This link has expired</h1>
  <p class="bio" style="margin-top:8px">Expert links last 24 hours. Ask Wi your question again on WhatsApp for a fresh one.</p>
</div></div></div>"""
    return _page("Link expired", body)
