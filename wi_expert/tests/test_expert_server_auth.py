"""Who the caller is (wi_expert/auth.py): the user id the gate forwards counts
only with a valid service token, and the user is read from the database."""
import uuid

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from wi_common.db.models import User
from wi_common.security.gate import USER_ID_HEADER
from wi_expert.auth import CurrentUser, get_signed_in_user_or_none
from wi_expert.tests.conftest import SERVICE_TOKEN, live_db, requires_db  # noqa: F401 - fixture

app = FastAPI()


@app.get("/required")
async def required(user: User = CurrentUser) -> dict[str, str]:
    return {"id": str(user.id), "name": user.name or ""}


@app.get("/optional")
async def optional(request: Request) -> dict[str, str | None]:
    user = await get_signed_in_user_or_none(request)
    return {"id": str(user.id) if user else None}


@pytest.fixture
def client(service_token):
    return TestClient(app)


@requires_db
def test_the_forwarded_user_with_a_valid_token_is_the_current_user(live_db, client):  # noqa: F811
    user = live_db.user(name="Asha", phone_number="+918000000101")
    response = client.get("/required", headers={"X-Service-Token": SERVICE_TOKEN, USER_ID_HEADER: str(user.id)})
    assert response.status_code == 200 and response.json() == {"id": str(user.id), "name": "Asha"}


@requires_db
def test_the_user_id_is_worth_nothing_without_the_token(live_db, client):  # noqa: F811
    user = live_db.user(name="Asha", phone_number="+918000000102")
    for headers in ({USER_ID_HEADER: str(user.id)}, {USER_ID_HEADER: str(user.id), "X-Service-Token": "wrong"}):
        assert client.get("/required", headers=headers).status_code == 401
        assert client.get("/optional", headers=headers).json() == {"id": None}


@requires_db
def test_a_missing_malformed_or_unknown_user_is_refused(live_db, client):  # noqa: F811
    token = {"X-Service-Token": SERVICE_TOKEN}
    assert client.get("/required", headers=token).json() == {"detail": "Not signed in"}
    assert client.get("/required", headers={**token, USER_ID_HEADER: "not-a-uuid"}).status_code == 401
    gone = client.get("/required", headers={**token, USER_ID_HEADER: str(uuid.uuid4())})
    assert gone.status_code == 401 and gone.json() == {"detail": "Session refers to a deleted account"}
    for headers in (token, {**token, USER_ID_HEADER: "not-a-uuid"}, {**token, USER_ID_HEADER: str(uuid.uuid4())}):
        assert client.get("/optional", headers=headers).json() == {"id": None}


@requires_db
def test_the_optional_user_is_there_when_the_gate_sent_one(live_db, client):  # noqa: F811
    user = live_db.user(name="Asha", phone_number="+918000000103")
    response = client.get("/optional", headers={"X-Service-Token": SERVICE_TOKEN, USER_ID_HEADER: str(user.id)})
    assert response.json() == {"id": str(user.id)}
