"""POST /api/me/expert/ai/transcribe: a voice note from "Tell us about you" →
text, through llm_gateway's atranscribe (faked here; the gateway's own tests
cover the real request). The real app against the disposable Postgres.
"""
from datetime import UTC, datetime

import pytest

from llm_gateway.clients import TranscriptionUnavailable
from llm_gateway.usage import Feature
from wi_common.tests.test_web_live_db import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_web_service.config import get_settings
from wi_web_service.expert_onboarding import ai

V = "2026-12-01"
START = {"consents": [{"kind": "terms", "version": V}, {"kind": "privacy_notice", "version": V}]}
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200
MP4 = b"\x00\x00\x00\x20ftypM4A " + b"\x00" * 200


@pytest.fixture
def heard(monkeypatch):
    calls = []

    async def fake(audio, filename, content_type, *, provider, model, api_key, base_url="", usage):
        calls.append({"filename": filename, "content_type": content_type, "model": model,
                      "feature": usage.feature, "bytes": len(audio)})
        return "  I treat dogs and cats.  ".strip()

    monkeypatch.setattr(ai, "atranscribe", fake)
    return calls


@pytest.fixture
def expert(live_db, client, monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_markets", "IN,US")
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    signed.post("/api/me/expert", json=START)
    return signed, user


def send(signed, data: bytes, content_type="audio/webm"):
    return signed.post("/api/me/expert/ai/transcribe", files={"file": ("voice", data, content_type)})


@requires_db
def test_the_voice_consent_comes_first(expert, heard):
    signed, _ = expert
    response = send(signed, WEBM)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "consent_required"
    assert response.json()["detail"]["kind"] == "voice" and heard == []


@requires_db
@pytest.mark.parametrize("data,name,content_type", [
    (WEBM, "voice.webm", "audio/webm"),     # Chrome, Android
    (MP4, "voice.m4a", "audio/mp4"),        # Safari, iOS
])
def test_a_recording_becomes_text_and_nothing_is_kept(expert, heard, live_db, data, name, content_type):
    from sqlalchemy import select

    from wi_common.db.models import Expert

    signed, _ = expert
    signed.post("/api/me/expert/consents", json={"kind": "voice", "version": V})
    response = send(signed, data, "application/octet-stream")   # the browser's type isn't trusted
    assert response.status_code == 200 and response.json() == {"text": "I treat dogs and cats."}
    assert heard == [{"filename": name, "content_type": content_type, "model": "gpt-4o-mini-transcribe",
                      "feature": Feature.EXPERT_ONBOARDING, "bytes": len(data)}]
    [stored] = live_db.scalars(select(Expert))
    assert stored.about_you is None   # the expert reviews it, then sends it with PUT about-you


@requires_db
@pytest.mark.parametrize("data,status,code", [
    (b"RIFF....WAVEfmt " + b"0" * 100, 415, "unsupported_file"),
    (b"\x1a\x45\xdf\xa3" + b"0" * (10 * 1024 * 1024), 413, "file_too_large"),
    (b"", 422, "validation"),
])
def test_bad_recordings_are_refused(expert, heard, data, status, code):
    signed, _ = expert
    signed.post("/api/me/expert/consents", json={"kind": "voice", "version": V})
    response = send(signed, data)
    assert response.status_code == status and response.json()["detail"]["code"] == code
    assert heard == []


@requires_db
def test_silence_and_provider_failures(expert, monkeypatch):
    signed, _ = expert
    signed.post("/api/me/expert/consents", json={"kind": "voice", "version": V})

    async def silent(*a, **k):
        return ""

    monkeypatch.setattr(ai, "atranscribe", silent)
    assert send(signed, WEBM).json()["detail"]["code"] == "no_speech"

    async def broken(*a, **k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(ai, "atranscribe", broken)
    response = send(signed, WEBM)
    assert response.status_code == 502 and response.json()["detail"]["code"] == "ai_failed"

    async def unavailable(*a, **k):
        raise TranscriptionUnavailable("anthropic")

    monkeypatch.setattr(ai, "atranscribe", unavailable)
    assert send(signed, WEBM).status_code == 503


@requires_db
def test_transcriptions_count_against_the_daily_cap(expert, heard, live_db):
    from wi_common.db.models import LLMUsageDaily

    signed, user = expert
    signed.post("/api/me/expert/consents", json={"kind": "voice", "version": V})
    live_db.add(LLMUsageDaily(day=datetime.now(UTC).date(), user_id=user.id, feature=Feature.EXPERT_ONBOARDING.value,
                              model="m", calls=ai.AI_CALLS_PER_DAY, input_tokens=0, output_tokens=0, cost_usd=0))
    assert send(signed, WEBM).status_code == 429 and heard == []
