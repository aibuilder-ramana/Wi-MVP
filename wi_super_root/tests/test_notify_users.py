"""POST /internal/notify-users: wi-expert's booking notices, sent on WhatsApp."""
import uuid

import pytest
from fastapi.testclient import TestClient

from wi_super_root import internal_api


class _Rows:
    def __init__(self, phones):
        self.phones = phones

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement):
        user_id = statement.compile().params["id_1"]
        phone = self.phones.get(user_id)
        return type("R", (), {"scalar_one_or_none": lambda self: phone})()


@pytest.fixture
def app(monkeypatch):
    from fastapi import FastAPI

    monkeypatch.setattr(internal_api, "require_service_token", lambda: None)
    application = FastAPI()
    application.include_router(internal_api.router)
    application.dependency_overrides[internal_api.require_service_token] = lambda: None
    return application


def test_each_message_goes_to_its_users_phone(app, monkeypatch):
    known, unknown, refused = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    monkeypatch.setattr(internal_api.db_manager, "session", _Rows({known: "+15550100001", refused: "+15550100002"}))
    sends = []

    def send(phone, text):
        sends.append((phone, text))
        return None if phone == "+15550100002" else "wamid.1"

    monkeypatch.setattr(internal_api, "send_text_message", send)
    body = {"messages": [{"user_id": str(u), "text": "Booked"} for u in (known, unknown, refused)]}
    answer = TestClient(app).post("/internal/notify-users", json=body)
    assert answer.json() == {"sent": [True, False, False]}
    assert [phone for phone, _ in sends] == ["+15550100001", "+15550100002"]
