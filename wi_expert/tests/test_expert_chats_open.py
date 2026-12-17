"""Opening an expert chat by hand (wi_expert/expert_chats/: service.py,
internal.py) and the local seed script, against a disposable Postgres
(fixtures in test_web_live_db). The flags, the service token, R12 (an expertise
is offered only if it needs no credential or has a verified one) and chat reuse.
"""
import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

from wi_common.config import get_settings as common_settings
from wi_common.db.models import (
    Expert,
    ExpertChat,
    ExpertChatMessage,
    ExpertCredential,
    ExpertExpertise,
    ExpertTwin,
    TaxonomyDomain,
    TaxonomyExpertise,
    User,
)
from wi_expert.config import AppConfig, get_settings
from wi_expert.expert_chats import service
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures

TOKEN = "test-service-token"  # noqa: S105 - a fake token for the test settings
OPEN = "/internal/expert-chats/open"
VET_US = {"registers": ["State veterinary board"], "number_label": "License number", "what": "Looked up in the register."}
QUESTION = "  How do I plan the family budget for next year given two kids?  "

_spec = importlib.util.spec_from_file_location(
    "dev_seed_expert_chat", Path(__file__).resolve().parents[2] / "scripts" / "dev_seed_expert_chat.py")
assert _spec and _spec.loader
seed_script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(seed_script)


@pytest.fixture
def chats_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    return {"X-Service-Token": TOKEN}


def _seed(live_db) -> uuid.UUID:
    """The taxonomy (normally from the migrations) and then the seed script."""
    live_db.add(TaxonomyDomain(id="pet_care", name="Pet care"), TaxonomyDomain(id="taxes", name="Taxes"))
    live_db.add(
        TaxonomyExpertise(id="dog_walker", domain_id="pet_care", name="Dog walker"),
        TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian",
                          credential_rules={"US": VET_US}),
        TaxonomyExpertise(id="tax_expert", domain_id="taxes", name="Tax expert"),
    )
    return _run_seed(live_db)


def _run_seed(live_db) -> uuid.UUID:
    async def go() -> uuid.UUID:
        async with live_db.factory() as session:
            expert_id = await seed_script.seed(session)
            await session.commit()
            return expert_id
    return run(go())


def _consumer(live_db) -> User:
    return live_db.scalars(select(User).where(User.phone_number == seed_script.TEST_USER_PHONE))[0]


def _count(live_db, model) -> int:
    return live_db.scalars(select(func.count()).select_from(model))[0]


def _open(client, headers, expert_id, **body):
    body = {"user_phone": seed_script.TEST_USER_PHONE, "expert_id": str(expert_id), "question": QUESTION, **body}
    return client.post(OPEN, json=body, headers=headers)


# ---------------------------------------------------------------- flags and the token

@requires_db
def test_everything_is_a_404_while_the_flag_is_off(live_db, client, monkeypatch):
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    expert_id = _seed(live_db)
    assert _open(client, {"X-Service-Token": TOKEN}, expert_id).status_code == 404


@requires_db
@pytest.mark.parametrize("headers", [{}, {"X-Service-Token": "wrong"}])
def test_the_service_token_is_required(live_db, client, chats_on, headers):
    client.headers.pop("X-Service-Token")      # the client sends it by default, as the gate does
    expert_id = _seed(live_db)
    assert _open(client, headers, expert_id).status_code == 401
    assert _count(live_db, ExpertChat) == 0


def test_the_flags_default_to_off_and_mock(monkeypatch):
    for alias in ("EXPERT_CHATS_ENABLED", "EXPERT_TWIN_MODE", "EXPERT_TWIN_MODEL", "EXPERT_CHAT_LINK_TTL_HOURS",
                  "EXPERT_LLM_MODEL"):
        monkeypatch.delenv(alias, raising=False)
    app = AppConfig(_env_file=None)
    assert app.expert_chats_enabled is False
    assert app.expert_chat_link_ttl_hours == 24
    assert app.expert_twin_mode == "mock" and app.expert_twin_live() is False
    assert app.expert_twin_model_name() == app.expert_llm_model          # empty = the onboarding's model
    monkeypatch.setenv("EXPERT_TWIN_MODE", " Live ")
    monkeypatch.setenv("EXPERT_TWIN_MODEL", "some-model")
    app = AppConfig(_env_file=None)
    assert app.expert_twin_live() is True and app.expert_twin_model_name() == "some-model"


# ---------------------------------------------------------------- opening a chat

@requires_db
def test_opening_a_chat_stores_the_question_and_the_twin(live_db, client, chats_on):
    expert_id = _seed(live_db)
    response = _open(client, chats_on, expert_id, expertise_id="dog_walker")
    assert response.status_code == 200 and set(response.json()) == {"chat_id", "url"}

    chat = live_db.get(ExpertChat, uuid.UUID(response.json()["chat_id"]))
    assert chat.user_id == _consumer(live_db).id and chat.expert_id == expert_id
    assert chat.expertise_id == "dog_walker" and chat.topic == "How do I plan the family"
    assert chat.twin_enabled and chat.twin_turns == 0 and chat.first_reply_at is None
    twin = live_db.scalars(select(ExpertTwin))[0]
    assert twin.expert_id == expert_id and chat.twin_id == twin.id

    [message] = live_db.scalars(select(ExpertChatMessage))
    assert (message.chat_id, message.sender, message.kind, message.status) == (chat.id, "user", "text", "done")
    assert message.body == QUESTION.strip()
    assert chat.last_message_at == message.created_at


@requires_db
def test_the_user_can_come_by_id_and_the_topic_can_be_given(live_db, client, chats_on):
    expert_id = _seed(live_db)
    response = _open(client, chats_on, expert_id, user_phone=None, user_id=str(_consumer(live_db).id),
                     topic="  family budget  ")
    assert response.status_code == 200
    assert live_db.get(ExpertChat, uuid.UUID(response.json()["chat_id"])).topic == "family budget"


@requires_db
@pytest.mark.parametrize("who", [{"user_phone": None}, {"user_id": str(uuid.uuid4())}])
def test_exactly_one_of_user_id_and_phone(live_db, client, chats_on, who):
    expert_id = _seed(live_db)
    assert _open(client, chats_on, expert_id, **who).status_code == 422


@requires_db
def test_opening_again_reuses_the_chat_and_the_twin(live_db, client, chats_on):
    expert_id = _seed(live_db)
    first = _open(client, chats_on, expert_id).json()["chat_id"]
    second = _open(client, chats_on, expert_id, question="One more thing: what about taxes?",
                   expertise_id="dog_walker").json()["chat_id"]
    assert first == second
    assert (_count(live_db, ExpertChat), _count(live_db, ExpertTwin), _count(live_db, ExpertChatMessage)) == (1, 1, 2)
    chat = live_db.get(ExpertChat, uuid.UUID(first))
    assert chat.expertise_id == "dog_walker" and chat.topic == "How do I plan the family"
    last = live_db.scalars(select(ExpertChatMessage).order_by(ExpertChatMessage.seq.desc()))[0]
    assert chat.last_message_at == last.created_at and last.body.startswith("One more thing")


@requires_db
def test_unknown_user_or_expert_is_a_404(live_db, client, chats_on):
    expert_id = _seed(live_db)
    unknown_phone = _open(client, chats_on, expert_id, user_phone="+14155550123")
    assert unknown_phone.status_code == 404 and unknown_phone.json()["detail"]["code"] == "user_not_found"
    unknown_id = _open(client, chats_on, expert_id, user_phone=None, user_id=str(uuid.uuid4()))
    assert unknown_id.status_code == 404 and unknown_id.json()["detail"]["code"] == "user_not_found"
    no_expert = _open(client, chats_on, uuid.uuid4())
    assert no_expert.status_code == 404 and no_expert.json()["detail"]["code"] == "expert_not_found"
    assert _count(live_db, ExpertChat) == 0 and _count(live_db, ExpertTwin) == 0


@requires_db
def test_the_phone_must_match_every_digit(live_db, client, chats_on):
    """+91 with the test number's last ten digits is another person, not the test user."""
    expert_id = _seed(live_db)
    response = _open(client, chats_on, expert_id, user_phone="+913474417737")
    assert response.status_code == 404 and response.json()["detail"]["code"] == "user_not_found"


@requires_db
@pytest.mark.parametrize("sql,code", [
    ("UPDATE experts SET lifecycle='onboarding'", "expert_not_ready"),
    ("UPDATE experts SET blocked_reason='fraud'", "expert_blocked"),
])
def test_an_expert_who_is_not_ready_or_is_blocked_gets_no_chats(live_db, client, chats_on, sql, code):
    expert_id = _seed(live_db)
    live_db.sql(sql)
    response = _open(client, chats_on, expert_id)
    assert response.status_code == 409 and response.json()["detail"]["code"] == code
    assert _count(live_db, ExpertChat) == 0


@requires_db
def test_an_expert_cannot_consult_themselves(live_db, client, chats_on):
    expert_id = _seed(live_db)
    own_user = live_db.get(Expert, expert_id).user_id
    response = _open(client, chats_on, expert_id, user_phone=None, user_id=str(own_user))
    assert response.status_code == 422 and response.json()["detail"]["code"] == "own_expert"


@requires_db
@pytest.mark.parametrize("question", ["", "   ", "x" * (service.QUESTION_MAX_CHARS + 1)])
def test_the_question_must_be_there_and_not_too_long(live_db, client, chats_on, question):
    expert_id = _seed(live_db)
    assert _open(client, chats_on, expert_id, question=question).status_code == 422
    assert _count(live_db, ExpertChat) == 0


# ---------------------------------------------------------------- R12: offerable expertises

def _vet_credential(live_db, expert_id, status):
    mine = live_db.scalars(select(ExpertExpertise).where(
        ExpertExpertise.expert_id == expert_id, ExpertExpertise.expertise_id == "veterinarian"))[0]
    live_db.add(ExpertCredential(expert_expertise_id=mine.id, register="State veterinary board",
                                 registration_number="V-1", status=status))


@requires_db
def test_an_expertise_that_needs_a_credential_is_offered_only_when_verified(live_db, client, chats_on):
    expert_id = _seed(live_db)
    ask = lambda: _open(client, chats_on, expert_id, expertise_id="veterinarian")   # noqa: E731
    refused = ask()
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "expertise_not_offerable"   # missing
    _vet_credential(live_db, expert_id, "pending")
    assert ask().status_code == 422
    live_db.sql("UPDATE expert_credentials SET status='rejected'")
    assert ask().status_code == 422
    assert _count(live_db, ExpertChat) == 0
    live_db.sql("UPDATE expert_credentials SET status='verified'")
    assert ask().status_code == 200


@requires_db
@pytest.mark.parametrize("expertise", ["tax_expert", "no_such_expertise"])
def test_an_expertise_the_expert_does_not_have_is_not_offerable(live_db, client, chats_on, expertise):
    expert_id = _seed(live_db)
    response = _open(client, chats_on, expert_id, expertise_id=expertise)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "expertise_not_offerable"


@requires_db
def test_an_expertise_the_expert_has_not_confirmed_is_not_offerable(live_db, client, chats_on):
    expert_id = _seed(live_db)
    live_db.sql("UPDATE expert_expertises SET status='proposed' WHERE expertise_id='dog_walker'")
    assert _open(client, chats_on, expert_id, expertise_id="dog_walker").status_code == 422
    assert _open(client, chats_on, expert_id).status_code == 200        # no expertise: nothing to check


def test_the_topic_is_the_first_words_of_the_question():
    assert service.topic_from("  Is   it ok to\nwalk my dog twice a day in summer? ") == "Is it ok to walk my"
    assert service.topic_from("short one") == "short one"
    assert len(service.topic_from("w" * 500)) == service.TOPIC_MAX_CHARS


# ---------------------------------------------------------------- the seed script

@requires_db
def test_the_seed_is_idempotent_and_uses_no_real_phone(live_db):
    first = _seed(live_db)
    assert _run_seed(live_db) == first
    expert = live_db.get(Expert, first)
    assert (expert.lifecycle, expert.market, expert.first_name, expert.is_dummy) == (
        "registered", "US", "Pedro", True,
    )
    assert live_db.get(User, expert.user_id).phone_number == "+15550100001"
    assert _count(live_db, Expert) == 1 and _count(live_db, User) == 2
    assert _count(live_db, ExpertExpertise) == 2
    assert sorted(o.duration_minutes for o in live_db.scalars(select(seed_script.ExpertOffering))) == [30, 60]
    assert live_db.scalars(select(User).where(User.phone_number == "+13474417737"))


@requires_db
def test_the_seed_needs_the_taxonomy(live_db):
    with pytest.raises(RuntimeError, match="taxonomy"):
        _run_seed(live_db)


@pytest.mark.parametrize("url,env,ok", [
    ("postgresql+asyncpg://u:p@localhost:5432/wi", "development", True),
    ("postgresql+asyncpg://u:p@127.0.0.1:5432/wi", "development", True),
    ("postgresql+asyncpg://u:p@[::1]:5432/wi", "development", True),
    ("postgresql+asyncpg://u:p@db.example.com:5432/wi", "development", False),
    ("postgresql+asyncpg://u:p@maglev.proxy.rlwy.net:5432/railway", "development", False),
    ("postgresql+asyncpg://u:p@localhost:5432/wi", "production", False),
])
def test_the_seed_refuses_a_database_that_is_not_local(url, env, ok):
    if ok:
        seed_script.ensure_local_database(url, env)
    else:
        with pytest.raises(RuntimeError, match="Refusing"):
            seed_script.ensure_local_database(url, env)
