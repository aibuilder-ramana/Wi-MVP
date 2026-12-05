"""The ops deletion endpoint on wi-web-service: token required, every
account on the number deleted through the normal Delete-account path, and
an honest report of anything left."""
import uuid
from types import SimpleNamespace

import pytest

pytest.importorskip("wi_web_service")

from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_web_service.api import ops

TOKEN = "t" * 40


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(users=[uuid.uuid4(), uuid.uuid4()], deleted=[], super_root_calls=[], left={}, asked=[])

    async def user_ids_for(digits):
        state.asked.append(digits)
        return [u for u in state.users if u not in state.deleted]

    async def delete_account(user_id):
        state.deleted.append(user_id)

    async def rows_left(user_ids, digits):
        return state.left

    class _Http:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def delete(self, url):
            state.super_root_calls.append(url)
            import httpx
            return httpx.Response(200, request=httpx.Request("DELETE", url))

    monkeypatch.setattr(ops, "_user_ids_for", user_ids_for)
    monkeypatch.setattr(ops, "delete_account", delete_account)
    monkeypatch.setattr(ops, "_rows_left", rows_left)
    monkeypatch.setattr(ops.httpx, "AsyncClient", _Http)
    monkeypatch.setattr(ops, "get_settings", lambda: SimpleNamespace(admin=SimpleNamespace(super_root_url="http://sr")))
    import wi_common.security.service_auth as auth
    monkeypatch.setattr(auth, "get_settings", lambda: SimpleNamespace(
        security=SimpleNamespace(internal_service_token=TOKEN), app=SimpleNamespace(env="production")))

    app = FastAPI()
    app.include_router(ops.router)
    return state, TestClient(app)


@pytest.mark.parametrize("headers", [{}, {"X-Service-Token": "wrong"}])
def test_the_token_is_required(env, headers):
    state, client = env
    assert client.delete("/internal/ops/accounts/by-phone/8307952536", headers=headers).status_code == 401
    assert state.deleted == [] and state.super_root_calls == []


def test_every_account_on_the_number_is_deleted_and_reported(env):
    state, client = env
    response = client.delete("/internal/ops/accounts/by-phone/+91 83079 52536", headers={"X-Service-Token": TOKEN})
    assert response.status_code == 200
    assert response.json() == {"phone": "****2536", "accounts_deleted": 2, "complete": True, "left": {}}
    assert state.deleted == state.users
    # Every digit, country code included: never the last ten alone.
    assert state.asked[0] == "918307952536"
    assert state.super_root_calls == ["http://sr/internal/users/by-phone/918307952536"]


def test_anything_left_is_reported_not_hidden(env):
    state, client = env
    state.left = {"nudges": 1}
    body = client.delete("/internal/ops/accounts/by-phone/918307952536", headers={"X-Service-Token": TOKEN}).json()
    assert body["complete"] is False and body["left"] == {"nudges": 1}


def test_a_number_with_no_account_still_clears_whatsapp_history(env):
    state, client = env
    state.users = []
    body = client.delete("/internal/ops/accounts/by-phone/918307952536", headers={"X-Service-Token": TOKEN}).json()
    assert body["accounts_deleted"] == 0 and body["complete"] is True
    assert state.super_root_calls == ["http://sr/internal/users/by-phone/918307952536"]


def test_garbage_is_refused(env):
    _, client = env
    assert client.delete("/internal/ops/accounts/by-phone/12", headers={"X-Service-Token": TOKEN}).status_code == 400


def test_a_partial_number_is_refused(env):
    # A suffix this short could match (and delete) other people's threads.
    state, client = env
    assert client.delete("/internal/ops/accounts/by-phone/307952536", headers={"X-Service-Token": TOKEN}).status_code == 400
    assert state.deleted == [] and state.super_root_calls == []
