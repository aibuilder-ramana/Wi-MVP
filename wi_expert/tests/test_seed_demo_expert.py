"""scripts/seed_demo_expert.py: the demo expert the user app lists - idempotent,
labelled as a demo, offerable topics only, INR prices, and refusing a real
database without --production."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertExpertise, ExpertOffering, TaxonomyDomain, TaxonomyExpertise
from wi_expert.config import get_settings
from wi_expert.tests.support import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures

_spec = importlib.util.spec_from_file_location(
    "seed_demo_expert", Path(__file__).resolve().parents[2] / "scripts" / "seed_demo_expert.py")
assert _spec and _spec.loader
seed_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_script)


def _seed(live_db):
    async def go():
        async with live_db.factory() as session:
            expert_id = await seed_script.seed(session)
            await session.commit()
            return expert_id
    return run(go())


def _taxonomy(live_db):
    live_db.add(TaxonomyDomain(id="non_critical_health", name="Non-critical health"))
    live_db.add(TaxonomyExpertise(id="personal_trainer", domain_id="non_critical_health", name="Personal trainer"),
                TaxonomyExpertise(id="nutrition", domain_id="non_critical_health", name="Nutrition coach"))


@requires_db
def test_seeding_twice_gives_one_demo_expert_with_its_topics_and_prices(live_db):
    _taxonomy(live_db)
    first, second = _seed(live_db), _seed(live_db)
    assert first == second
    expert, = live_db.scalars(select(Expert))
    assert expert.lifecycle == "registered" and expert.market == "IN" and expert.is_dummy is True
    assert "demo" in expert.profile["headline"].lower() and "not a real person" in expert.profile["about"].lower()
    assert sorted(e.expertise_id for e in live_db.scalars(select(ExpertExpertise))) == ["nutrition", "personal_trainer"]
    assert sorted((o.duration_minutes, o.price_minor, o.currency) for o in live_db.scalars(select(ExpertOffering))) == [
        (30, 80000, "INR"), (60, 150000, "INR")]


@requires_db
def test_the_seeded_expert_is_listed_and_shows_her_topics_and_prices(live_db, client, monkeypatch):
    _taxonomy(live_db)
    expert_id = _seed(live_db)
    viewer = live_db.user(name="Aarav", phone_number="+918000000142")
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_directory_ids", str(expert_id))
    sign_in(client, viewer.id)
    profile = client.get("/api/experts").json()["experts"][0]["profile"]
    assert profile["name"] == "Meera Iyer" and profile["verified"] is False
    assert [x["name"] for x in profile["expertises"]] == ["Back, neck and posture", "Eating well at a desk job"]
    assert [o["price"] for o in profile["offerings"]] == ["₹800", "₹1,500"]


@pytest.mark.parametrize(("url", "env", "production", "ok"), [
    ("postgresql+asyncpg://u@localhost/wi", "development", False, True),
    ("postgresql+asyncpg://u@db.railway.internal/wi", "production", False, False),
    ("postgresql+asyncpg://u@db.railway.internal/wi", "production", True, True),
    ("postgresql+asyncpg://u@localhost/wi", "production", False, False),
])
def test_a_real_database_needs_the_production_flag(url, env, production, ok):
    if ok:
        seed_script.ensure_allowed(url, env, production)
    else:
        with pytest.raises(RuntimeError):
            seed_script.ensure_allowed(url, env, production)
