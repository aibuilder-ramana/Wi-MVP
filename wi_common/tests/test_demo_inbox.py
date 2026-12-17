"""The demo-expert inbox (wi_web_service/experts/gate/demo_inbox.py): the owner
opens the expert app as a demo expert. The gate sends as the demo expert only
for an owner, a listed demo expert marked demo in its data, and a request from
the expert app; everything else goes as the signed-in user."""
import uuid

import pytest

from wi_common.db.models import Expert
from wi_common.security.gate import USER_ID_HEADER
from wi_common.tests.test_expert_gate import _signed_in, _user, expert  # noqa: F401 - fixtures
from wi_common.tests.test_web_live_db import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_web_service.config import get_settings
from wi_web_service.experts.gate.demo_inbox import DEMO_AS_COOKIE

FROM_EXPERT_APP = {"referer": "https://testserver/experts/chats"}
FROM_USER_APP = {"referer": "https://testserver/expert-chat?chat=1"}


def _expert(live_db, *, email, is_dummy):  # noqa: F811
    account = _user(live_db)
    expert_id = uuid.uuid4()
    live_db.add(Expert(id=expert_id, user_id=account.id, market="IN", lifecycle="silver", first_name="Demo",
                       last_name="Person", email=email, is_dummy=is_dummy))
    return type("Row", (), {"id": expert_id})(), account


@pytest.fixture
def setup(live_db, monkeypatch):  # noqa: F811
    owner = _user(live_db)
    demo, demo_account = _expert(live_db, email="demo.ananya@example.com", is_dummy=True)
    # Even the old email convention cannot turn a real expert into a demo.
    real, _ = _expert(live_db, email="demo.real-person@example.com", is_dummy=False)
    app = get_settings().app
    monkeypatch.setattr(app, "demo_inbox_owner_ids", str(owner.id))
    monkeypatch.setattr(app, "demo_inbox_expert_ids", f"{demo.id},{real.id}")
    return owner, demo, demo_account, real


def _as(client, expert_id):  # noqa: F811
    client.cookies.set(DEMO_AS_COOKIE, str(expert_id))
    return client


@requires_db
def test_the_owner_acts_as_a_demo_expert_from_the_expert_app_only(live_db, client, expert, setup):  # noqa: F811
    owner, demo, demo_account, _ = setup
    _as(_signed_in(client, owner), demo.id)
    client.get("/api/chats", headers=FROM_EXPERT_APP)
    assert expert.last["headers"][USER_ID_HEADER.lower()] == str(demo_account.id)
    # The user app (another tab) stays the owner's own.
    client.get("/api/chats", headers=FROM_USER_APP)
    assert expert.last["headers"][USER_ID_HEADER.lower()] == str(owner.id)
    # The choice never travels to wi-expert.
    assert DEMO_AS_COOKIE not in expert.last["headers"].get("cookie", "")


@requires_db
def test_someone_else_with_the_cookie_is_themselves(live_db, client, expert, setup):  # noqa: F811
    _, demo, _, _ = setup
    stranger = _user(live_db)
    _as(_signed_in(client, stranger), demo.id).get("/api/chats", headers=FROM_EXPERT_APP)
    assert expert.last["headers"][USER_ID_HEADER.lower()] == str(stranger.id)
    assert client.get("/api/demo-inbox").status_code == 404
    assert client.post("/api/demo-inbox/act-as", json={"expert_id": str(demo.id)}).status_code == 404


@requires_db
def test_a_real_expert_is_never_opened_even_when_listed(live_db, client, expert, setup):  # noqa: F811
    owner, _, _, real = setup
    _as(_signed_in(client, owner), real.id).get("/api/chats", headers=FROM_EXPERT_APP)
    assert expert.last["headers"][USER_ID_HEADER.lower()] == str(owner.id)
    assert client.post("/api/demo-inbox/act-as", json={"expert_id": str(real.id)}).status_code == 404
    listed = client.get("/api/demo-inbox").json()["experts"]
    assert [e["id"] for e in listed] == [str(setup[1].id)]


@requires_db
def test_the_owner_starts_and_stops(live_db, client, expert, setup):  # noqa: F811
    owner, demo, _, _ = setup
    _signed_in(client, owner)
    started = client.post("/api/demo-inbox/act-as", json={"expert_id": str(demo.id)})
    assert started.status_code == 200 and started.json()["acting"] == str(demo.id)
    assert client.get("/api/demo-inbox").json()["acting"] == str(demo.id)
    stopped = client.post("/api/demo-inbox/act-as", json={"expert_id": None})
    assert stopped.json()["acting"] is None
    assert client.post("/api/demo-inbox/act-as", json={"expert_id": str(uuid.uuid4())}).status_code == 404


def test_off_by_default():
    app = get_settings().app
    assert app.demo_inbox_owner_ids == "" and app.demo_inbox_expert_ids == ""
