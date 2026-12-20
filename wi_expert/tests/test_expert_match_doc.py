"""The expert's match document (expert_chats/match_doc.py, matching plan 2.2):
written from the expert's own data, read by the matcher, and rewritten in the
background when that data changes."""
import asyncio
import json
import uuid

from wi_common.db.models import Expert
from wi_expert.expert_chats import match_doc, suggest
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_suggest import ASKED, REAL_PICK, listed  # noqa: F401 - fixture

DOC = ("Helps with: dogs that stop eating, behaviour changes, vaccines.\nBest for: dog and cat owners.\n"
       "Background: ten years in small-animal practice.")


@requires_db
def test_a_written_document_is_kept_with_its_fingerprint_and_goes_stale_on_an_edit(live_db, match_model):  # noqa: F811
    from wi_expert.tests.test_expert_chats_api import _seed

    expert_id = _seed(live_db)
    match_model.reply = DOC
    assert run(match_doc.write_for(expert_id)) is True
    expert = live_db.get(Expert, expert_id)
    text, written_from = match_doc.stored_document(expert)
    assert text == DOC and written_from

    async def stale() -> bool:
        from wi_common.db.session import db_manager
        from wi_expert.expert_chats.expert_profile import profile_of
        async with db_manager.session() as session:
            row = await session.get(Expert, expert_id)
            return match_doc.is_stale(row, await profile_of(session, row))

    assert run(stale()) is False
    live_db.sql("UPDATE experts SET profile = jsonb_set(profile, '{about}', '\"Now also exotic pets.\"') WHERE id = :id",
                id=expert_id)
    assert run(stale()) is True                                               # the edit makes it stale
    assert match_doc.stored_document(live_db.get(Expert, expert_id))[0] == DOC   # the old text serves meanwhile


@requires_db
def test_a_failed_write_keeps_the_last_good_document(live_db, match_model):  # noqa: F811
    from wi_expert.tests.test_expert_chats_api import _seed

    expert_id = _seed(live_db)
    match_model.reply = DOC
    run(match_doc.write_for(expert_id))
    match_model.reply = RuntimeError("provider down")
    assert run(match_doc.write_for(expert_id)) is False
    assert match_doc.stored_document(live_db.get(Expert, expert_id))[0] == DOC


@requires_db
def test_the_matcher_reads_the_document_and_puts_the_experts_first(live_db, client, listed, match_model, monkeypatch):  # noqa: F811
    live_db.sql("UPDATE experts SET profile = jsonb_set(profile, '{match_doc}', CAST(:e AS jsonb)) WHERE id = :id",
                e=json.dumps({"version": 1, "text": DOC, "fingerprint": "x"}), id=listed)
    match_model.reply = DOC
    seen = {}

    async def answer(_client, _system, prompt, *_a, **_k):
        seen["prompt"] = prompt
        return json.dumps({"ranked": [{"pick": 1, "fit": 0.9, "reason": "Fits."}]})

    monkeypatch.setattr(suggest, "_client", lambda _user_id: None)
    monkeypatch.setattr(suggest, "acomplete", answer)
    monkeypatch.setattr(suggest, "pick", REAL_PICK)                       # the real ranking, a fake model
    from wi_common.security.gate import EXPERT_SUGGEST_PATH
    assert client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()["expert_id"] == str(listed)
    prompt = seen["prompt"]
    assert DOC in prompt and "About:" not in prompt                       # the document, not the raw profile
    assert prompt.index("Experts:") < prompt.index("The user's message:")  # experts first: a cacheable prefix
    assert match_model.calls == ["Pedro Expert"]                          # its fingerprint "x" is stale: rewritten


def test_a_burst_of_matches_starts_one_rewrite_per_expert(monkeypatch):
    started: list[uuid.UUID] = []

    async def write(expert_id, **_k):
        started.append(expert_id)
        await asyncio.sleep(0.01)
        return True

    monkeypatch.setattr(match_doc, "write_for", write)
    one = uuid.uuid4()

    async def burst() -> None:
        match_doc.refresh_stale([one, one])
        match_doc.refresh_stale([one])
        await asyncio.sleep(0.05)

    asyncio.run(burst())
    assert started == [one]
