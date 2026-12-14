"""The dummy expert of the user app (wi_expert/demo_experts): off by default,
scripted replies, times on offer at the third message, demo booking."""
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_expert.auth import get_current_user
from wi_expert.config import get_settings
from wi_expert.demo_experts import data
from wi_expert.demo_experts import router as demo

USER = SimpleNamespace(id=uuid.uuid4(), name="Aarav")


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(demo.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    demo._CHATS.clear()
    demo._BOOKINGS.clear()
    monkeypatch.setattr(get_settings().app, "demo_experts_enabled", True)
    return TestClient(app)


def test_off_by_default_no_expert_is_listed_and_the_rest_is_404(client, monkeypatch):
    monkeypatch.setattr(get_settings().app, "demo_experts_enabled", False)
    assert client.get("/api/experts").json() == {"experts": []}
    assert client.get(f"/api/experts/{data.EXPERT_ID}").status_code == 404
    assert client.post(f"/api/experts/{data.EXPERT_ID}/messages", json={"text": "hi"}).status_code == 404


def test_the_dummy_expert_is_listed_and_marked_as_a_demo(client):
    experts = client.get("/api/experts").json()["experts"]
    assert [e["id"] for e in experts] == [data.EXPERT_ID] and experts[0]["demo"] is True
    assert client.get("/api/experts/someone-else").status_code == 404


def test_the_chat_opens_with_a_greeting_and_each_message_gets_the_next_scripted_reply(client):
    url = f"/api/experts/{data.EXPERT_ID}/messages"
    assert [m["role"] for m in client.get(url).json()["messages"]] == ["expert"]
    first = client.post(url, json={"text": "My lower back hurts"}).json()["messages"]
    assert [m["role"] for m in first] == ["user", "expert"] and first[1]["text"] == data.SCRIPT[0]
    client.post(url, json={"text": "Better when I walk"})
    third = client.post(url, json={"text": "Ok"}).json()["messages"][1]
    assert third["kind"] == "slots" and len(third["slots"]) == 3
    assert len(client.get(url).json()["messages"]) == 7


def test_booking_a_free_time_confirms_with_a_demo_payment_and_shows_in_the_chat(client):
    slot = client.get(f"/api/experts/{data.EXPERT_ID}/slots").json()["slots"][0]
    booking = client.post(f"/api/experts/{data.EXPERT_ID}/bookings", json={"slot_id": slot["id"]}).json()
    assert booking["status"] == "booked" and booking["payment"] == {"method": "upi", "status": "demo", "charged": 0}
    kinds = [m["kind"] for m in client.get(f"/api/experts/{data.EXPERT_ID}/messages").json()["messages"]]
    assert "booked" in kinds
    assert client.get(f"/api/experts/{data.EXPERT_ID}").json()["next_call"]["id"] == slot["id"]


def test_a_time_that_is_not_free_is_refused(client):
    response = client.post(f"/api/experts/{data.EXPERT_ID}/bookings", json={"slot_id": "200001010900"})
    assert response.status_code == 409
