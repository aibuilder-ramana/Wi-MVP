"""scripts/seed_demo_experts.py: the demo experts for trying the expert card and
chats end to end (owner, 2026-12-17) - idempotent, labelled as demos,
recommendable (finished, confirmed areas, INR prices), fictional numbers."""
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertExpertise, ExpertOffering, TaxonomyDomain, TaxonomyExpertise, User
from wi_expert.tests.support import live_db, requires_db, run  # noqa: F401 - fixtures

_spec = importlib.util.spec_from_file_location(
    "seed_demo_experts", Path(__file__).resolve().parents[2] / "scripts" / "seed_demo_experts.py")
assert _spec and _spec.loader
seed_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_script)


def _seed_all(live_db):  # noqa: F811
    async def go():
        async with live_db.factory() as session:
            known = {slug for demo in seed_script.DEMOS for slug, _ in demo.expertises}
            ids = [await seed_script.seed_one(session, demo, known) for demo in seed_script.DEMOS]
            await session.commit()
            return ids
    return run(go())


def _taxonomy(live_db):  # noqa: F811
    slugs = {slug for demo in seed_script.DEMOS for slug, _ in demo.expertises}
    live_db.add(TaxonomyDomain(id="demo", name="Demo"))
    live_db.add(*[TaxonomyExpertise(id=slug, domain_id="demo", name=slug, describe=slug) for slug in sorted(slugs)])


@requires_db
def test_seeding_twice_gives_the_same_demo_experts_ready_to_be_recommended(live_db):  # noqa: F811
    _taxonomy(live_db)
    first, second = _seed_all(live_db), _seed_all(live_db)
    assert first == second and len(first) == len(seed_script.DEMOS) == 5
    experts = live_db.scalars(select(Expert))
    assert {e.lifecycle for e in experts} == {"silver"}
    assert all(e.is_dummy for e in experts)
    assert all(e.profile["headline"].startswith("Demo expert") and "not a real person" in e.about_you["answer"]
               for e in experts)
    assert all(row.status == "confirmed" for row in live_db.scalars(select(ExpertExpertise)))
    assert {o.currency for o in live_db.scalars(select(ExpertOffering))} == {"INR"}
    assert len(live_db.scalars(select(ExpertOffering))) == 10
    assert all(u.phone_number.startswith("+1555010") for u in live_db.scalars(select(User)))


def test_a_real_database_needs_production_on_purpose():
    with pytest.raises(RuntimeError):
        seed_script.ensure_allowed("postgresql+asyncpg://u@db.example.com/wi", "development", production=False)
    with pytest.raises(RuntimeError):
        seed_script.ensure_allowed("postgresql+asyncpg://u@localhost/wi", "production", production=False)
    seed_script.ensure_allowed("postgresql+asyncpg://u@db.example.com/wi", "production", production=True)
