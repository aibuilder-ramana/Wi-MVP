"""GET/POST /api/experts... for the user app (see __init__.py: all mocked).

GET  /api/experts                         the experts this user can chat with
GET  /api/experts/{expert_id}             one expert's profile
GET  /api/experts/{expert_id}/messages    the chat with that expert
POST /api/experts/{expert_id}/messages    send one; the expert's reply comes back with it
GET  /api/experts/{expert_id}/slots       free call times
POST /api/experts/{expert_id}/bookings    book a time (demo payment: nothing is charged)
"""
import uuid
from datetime import UTC, datetime
from threading import Lock
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from wi_common.db.models import User

from ..auth import CurrentUser
from ..config import get_settings
from . import data

router = APIRouter(tags=["demo-experts"])

Message = dict[str, Any]

# (user id, expert id) -> messages. In memory on purpose (mocked; resets on restart).
_CHATS: dict[tuple[uuid.UUID, str], list[Message]] = {}
_BOOKINGS: dict[tuple[uuid.UUID, str], dict[str, Any]] = {}
_LOCK = Lock()


class SendBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class BookBody(BaseModel):
    slot_id: str = Field(min_length=12, max_length=12, pattern=r"^\d{12}$")
    note: str = Field(default="", max_length=1000)
    pay_with: Literal["upi", "card", "netbanking"] = "upi"


def _enabled() -> bool:
    return get_settings().app.demo_experts_enabled


def _expert(expert_id: str) -> dict[str, Any]:
    if not _enabled() or expert_id != data.EXPERT_ID:
        raise HTTPException(status_code=404, detail="No such expert")
    return data.EXPERT


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _message(role: str, text: str, kind: str = "text", **extra: Any) -> Message:
    return {"id": uuid.uuid4().hex, "role": role, "text": text, "kind": kind, "at": _now(), **extra}


def _chat(user: User, expert_id: str) -> list[Message]:
    key = (user.id, expert_id)
    if key not in _CHATS:
        _CHATS[key] = [_message("expert", data.GREETING)]
    return _CHATS[key]


def _summary(expert: dict[str, Any], user: User) -> dict[str, Any]:
    chat = _CHATS.get((user.id, expert["id"]), [])
    last = chat[-1]["text"] if chat else data.GREETING
    booking = _BOOKINGS.get((user.id, expert["id"]))
    return {**expert, "last_message": last, "next_call": booking["slot"] if booking else None}


@router.get("/api/experts")
async def list_experts(user: User = CurrentUser) -> dict[str, list[dict[str, Any]]]:
    if not _enabled():
        return {"experts": []}
    with _LOCK:
        return {"experts": [_summary(data.EXPERT, user)]}


@router.get("/api/experts/{expert_id}")
async def get_expert(expert_id: str, user: User = CurrentUser) -> dict[str, Any]:
    expert = _expert(expert_id)
    with _LOCK:
        return _summary(expert, user)


@router.get("/api/experts/{expert_id}/messages")
async def get_messages(expert_id: str, user: User = CurrentUser) -> dict[str, list[Message]]:
    _expert(expert_id)
    with _LOCK:
        return {"messages": list(_chat(user, expert_id))}


@router.post("/api/experts/{expert_id}/messages")
async def send_message(expert_id: str, body: SendBody, user: User = CurrentUser) -> dict[str, list[Message]]:
    _expert(expert_id)
    with _LOCK:
        chat = _chat(user, expert_id)
        sent = _message("user", body.text.strip())
        chat.append(sent)
        turn = sum(1 for m in chat if m["role"] == "user") - 1
        text = data.SCRIPT[min(turn, len(data.SCRIPT) - 1)]
        offers_times = turn == 2 and (user.id, expert_id) not in _BOOKINGS
        reply = _message("expert", text, "slots" if offers_times else "text",
                         slots=data.slots(datetime.now(UTC))[:3] if offers_times else None)
        chat.append(reply)
        return {"messages": [sent, reply]}


@router.get("/api/experts/{expert_id}/slots")
async def get_slots(expert_id: str, user: User = CurrentUser) -> dict[str, list[dict[str, str]]]:
    _expert(expert_id)
    return {"slots": data.slots(datetime.now(UTC))}


@router.post("/api/experts/{expert_id}/bookings")
async def book(expert_id: str, body: BookBody, user: User = CurrentUser) -> dict[str, Any]:
    expert = _expert(expert_id)
    slot = next((s for s in data.slots(datetime.now(UTC)) if s["id"] == body.slot_id), None)
    if slot is None:
        raise HTTPException(status_code=409, detail="That time is no longer free. Please pick another.")
    booking = {
        "id": uuid.uuid4().hex,
        "expert_id": expert_id,
        "slot": slot,
        "price": expert["price"],
        "currency": expert["currency"],
        "minutes": expert["call_minutes"],
        "payment": {"method": body.pay_with, "status": "demo", "charged": 0},
        "status": "booked",
    }
    with _LOCK:
        _BOOKINGS[(user.id, expert_id)] = booking
        chat = _chat(user, expert_id)
        chat.append(_message("event", f"Call booked · {slot['day']}, {slot['time']} · ₹{expert['price']}", "booked"))
        if body.note.strip():
            chat.append(_message("user", body.note.strip()))
        chat.append(_message("expert", "Booked. I’ll read our chat before the call. See you then!"))
    return booking
