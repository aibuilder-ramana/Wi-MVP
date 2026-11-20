"""POST /internal/nudges/fire: only Google's Cloud Tasks may call it."""
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from wi_nudges.config import get_config
from wi_super_root.agent.channel import nudges_fire

FIRE_URL = "https://wi-super-root.example/internal/nudges/fire"
INVOKER = "wi-nudges-tasks@p.iam.gserviceaccount.com"


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(nudges_fire.router)
    return TestClient(app)


@pytest.fixture
def configured(monkeypatch):
    cfg = get_config()
    monkeypatch.setattr(cfg, "cloud_tasks_queue", "projects/p/locations/l/queues/q")
    monkeypatch.setattr(cfg, "cloud_tasks_fire_url", FIRE_URL)
    monkeypatch.setattr(cfg, "cloud_tasks_invoker", INVOKER)
    monkeypatch.setattr(cfg, "cloud_tasks_credentials", SecretStr("{}"))


def test_without_cloud_tasks_configured_the_route_does_not_exist(client):
    assert client.post("/internal/nudges/fire", json={"occurrence_id": str(uuid.uuid4())}).status_code == 404


def test_a_call_without_googles_token_is_refused(client, configured, monkeypatch):
    fired = []
    monkeypatch.setattr(nudges_fire.delivery, "fire_occurrence", lambda *a: fired.append(a))
    response = client.post("/internal/nudges/fire", json={"occurrence_id": str(uuid.uuid4())},
                           headers={"Authorization": "Bearer forged"})
    assert response.status_code == 401 and fired == []


def test_a_signed_call_fires_that_occurrence(client, configured, monkeypatch):
    checked = {}

    def verify(authorization, *, audience, service_account, purpose):
        checked.update(authorization=authorization, audience=audience, service_account=service_account)
        return True

    async def fire(sender, occurrence_id):
        checked["occurrence_id"] = occurrence_id
        return "sent"

    monkeypatch.setattr(nudges_fire, "verify_google_oidc", verify)
    monkeypatch.setattr(nudges_fire.delivery, "fire_occurrence", fire)
    occurrence_id = uuid.uuid4()
    response = client.post("/internal/nudges/fire", json={"occurrence_id": str(occurrence_id)},
                           headers={"Authorization": "Bearer google-signed"})
    assert response.status_code == 200 and response.json() == {"outcome": "sent"}
    assert checked == {"authorization": "Bearer google-signed", "audience": FIRE_URL,
                       "service_account": INVOKER, "occurrence_id": occurrence_id}


def test_reconcile_refuses_a_call_without_googles_token(client, configured, monkeypatch):
    ran = []
    monkeypatch.setattr(nudges_fire.scheduling, "reconcile", lambda **kw: ran.append(kw))
    assert client.post("/internal/nudges/reconcile", json={}, headers={"Authorization": "Bearer forged"}).status_code == 401
    assert ran == []


def test_cloud_scheduler_runs_reconcile_with_its_own_audience(client, configured, monkeypatch):
    audiences = []

    def verify(authorization, *, audience, service_account, purpose):
        audiences.append(audience)
        return service_account == INVOKER

    async def reconcile(*, region):
        return {"reaped": 0, "missing": 2, "overdue": 0, "region_len": len(region)}

    monkeypatch.setattr(nudges_fire, "verify_google_oidc", verify)
    monkeypatch.setattr(nudges_fire.scheduling, "reconcile", reconcile)
    response = client.post("/internal/nudges/reconcile", json={"region": "europe-west3"},
                           headers={"Authorization": "Bearer google-signed"})
    assert response.status_code == 200 and response.json()["missing"] == 2
    assert audiences == ["https://wi-super-root.example/internal/nudges/reconcile"]   # not the fire URL
