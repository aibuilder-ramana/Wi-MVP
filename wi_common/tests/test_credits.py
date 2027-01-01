"""Exercise the real usage SQL, ledger, session boundary and top-up command."""
import asyncio
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from llm_gateway import budget, pricing
from llm_gateway import credits as billing
from llm_gateway.usage import Feature, LLMUsage
from scripts import top_up_credits
from wi_common import credits
from wi_common.db.models import CreditTransaction as Tx
from wi_common.db.models import CreditWallet, UserStatus
from wi_common.db.session import db_manager
from wi_common.tests.test_web_live_db import TEST_URL, client, live_db, run, sign_in  # noqa: F401
from wi_web_service.api import chat


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("CREDITS_MODE", "on")
    for name in ("WELCOME", "EXPERT_TOTAL", "REQUEST_CAP", "SUPPORT_CONTACT", "LOW", "PREVIEW_USER_ID"):
        monkeypatch.delenv("CREDITS_" + name, raising=False)
    monkeypatch.setenv("DATABASE_URL", TEST_URL or "")
    monkeypatch.setattr(budget, "_conn", None)
    yield
    if budget._conn:
        budget._conn.close()


def test_precise_pricing_and_receipts():
    # Reasoning is already part of output. Cached input is part of the prompt.
    assert pricing.cost("gpt-6-luna", 3000, 600, pricing.Details(cached=1000)) == Decimal(".00051")
    assert pricing.cost("jev-1.14.0", 1, 0) == Decimal(".000000042")
    assert pricing.cost("gpt-4o-mini-transcribe", 120, 10, pricing.Details(audio=100)) == Decimal(".000375")
    assert pricing.cost("claude-sonnet-5", 400, 50, pricing.Details(cached=100, writes=200, hour=100)) == Decimal(".00137")
    assert credits.display(Decimal(".000001")) == "<0.01"
    for value in ("0.011", "0.025", "20.007"):
        total = Decimal(value)
        receipt = credits.receipt(total, Decimal(10), credits.split(total, total / 2, total))
        assert sum(Decimal(item["credits"]) for item in receipt["breakdown"]) == Decimal(receipt["used"])
        assert credits.line(receipt).endswith(" · Running low")


@pytest.mark.asyncio
async def test_scope_crosses_async_boundaries_and_resets():
    request = billing.CreditRequest.new(uuid4(), "web")
    with billing.charged_to(request):
        assert await asyncio.create_task(asyncio.to_thread(billing.current)) is request
        with billing.platform_paid():
            assert await asyncio.to_thread(billing.current) is None
        assert billing.current() is request
    assert billing.current() is None


def record(request, amount="0.01"):
    with billing.charged_to(request):
        budget.record_service_cost("exa-search", Decimal(amount), usage=LLMUsage(Feature.AGENT_RESEARCH, request.payer))
        assert not request.blocked


def test_shadow_preview_for_several_accounts(monkeypatch):
    first, second, other = uuid4(), uuid4(), uuid4()
    monkeypatch.setenv("CREDITS_MODE", "shadow")
    monkeypatch.setenv("CREDITS_PREVIEW_USER_ID", f"{first}, {str(second).upper()} ,")
    assert billing.visible(first) and billing.visible(second) and not billing.visible(other)
    monkeypatch.setenv("CREDITS_PREVIEW_USER_ID", "")
    assert not billing.visible(first)
    monkeypatch.setenv("CREDITS_MODE", "on")
    assert billing.visible(other)


def test_grants_concurrent_and_expert_upgrade(live_db):  # noqa: F811
    user = live_db.user()

    async def add(expert):
        async with db_manager.session() as session:
            await credits.grant(session, user.id, expert=expert)

    async def race():
        await asyncio.gather(*(add(i % 2 == 0) for i in range(8)))

    run(race())
    assert live_db.get(CreditWallet, user.id).balance == 500
    assert len(live_db.scalars(select(Tx))) == 2


def test_a_ledger_failure_never_blocks_sign_up(live_db, monkeypatch):  # noqa: F811
    # On mode: the account is created anyway; the first message repairs the missing grant.
    from wi_common.db.models import User
    from wi_common.utils.phone import find_or_create_user_by_phone

    real = credits._grant

    async def ledger_down(*args):
        raise RuntimeError("ledger down")

    async def sign_up():
        async with db_manager.session() as session:
            return (await find_or_create_user_by_phone(session, "+12025550177")).id

    monkeypatch.setattr(credits, "_grant", ledger_down)
    user_id = run(sign_up())
    assert live_db.get(User, user_id) is not None and live_db.get(CreditWallet, user_id) is None
    monkeypatch.setattr(credits, "_grant", real)
    assert run(credits.start(user_id, "web")) is not None
    assert live_db.get(CreditWallet, user_id).balance == 200


def test_one_charge_replayed_and_many_parallel(live_db):  # noqa: F811
    user = live_db.user()
    requests = [run(credits.start(user.id, "web")) for _ in range(20)]
    for request in requests:
        record(request)

    async def race():
        return await asyncio.gather(*(credits.finish(req) for req in [*requests, requests[0]]))

    results = run(race())
    assert results[0] == results[-1] and all(r["used"] == "1.00" for r in results)
    assert live_db.get(CreditWallet, user.id).balance == 180
    assert len(live_db.scalars(select(Tx).where(Tx.kind == "charge"))) == 20
    assert live_db.sql("select sum(credits) from credit_transactions").scalar() == 180
    assert live_db.sql("select sum(calls) from llm_usage").scalar() == 20


def test_chat_and_usage_last_answer_and_empty(live_db, client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CREDITS_WELCOME", "1.25")
    user = live_db.user(phone_number="+12025550112")
    sign_in(client, user.id)
    calls = []

    async def provider(*args):
        req = billing.current()
        calls.append(req)
        record(req, ".02")
        budget.record_usage("jev-1.14.0", 1, usage=LLMUsage(Feature.CRITICALITY, req.payer))
        return {"credits_ok": True, "messages": [{"text": "answer", "buttons": []}]}

    monkeypatch.setattr(chat, "_call", provider)
    response = client.post("/api/chat/messages", json={"text": "private message"})
    assert response.status_code == 200, response.text
    assert credits.line(response.json()["credits"]) == "◈ 1.25 credits used · 0.00 left · Running low"
    assert live_db.get(CreditWallet, user.id).balance == 0
    usage = client.get("/api/usage?welcome=true").json()
    assert "1.25" in usage["welcome"]
    assert "private message" not in str(usage)
    assert len(usage["activity"]) == 2 and usage["totals"]["used"] == "1.25"
    assert client.get("/api/usage?summary=true&welcome=true").json()["welcome"] is None
    refused = client.post("/api/chat/messages", json={"text": "another"})
    assert refused.status_code == 402 and "ramana@askwi.ai" in refused.text
    assert len(calls) == 1


def test_failed_request_and_cost_cap(live_db):  # noqa: F811
    user = live_db.user()
    req = run(credits.start(user.id, "web"))
    record(req, ".25")
    with billing.charged_to(req), pytest.raises(budget.LLMBudgetExceeded):
        budget.ensure_within_budget()
    assert run(credits.finish(req)) is None

    async def failed():
        async with credits.action(user.id):
            record(billing.current())
            raise TimeoutError

    with pytest.raises(TimeoutError):
        run(failed())
    assert live_db.get(CreditWallet, user.id).balance == 200
    assert not live_db.scalars(select(Tx).where(Tx.kind == "charge"))


def test_whatsapp_delivery_failure_rolls_back(live_db):  # noqa: F811
    from wi_super_root.whatsapp import turns
    from wi_super_root.whatsapp.reply import AgentReply

    user = live_db.user()
    key = uuid4()
    req = run(credits.start(user.id, "whatsapp", key=key))
    record(req)
    reply = AgentReply.from_text("Here you go")
    outcome = SimpleNamespace(credit_request=req, status="SUCCESS", agent_reply=reply)
    turn = SimpleNamespace(send_fn=lambda *_: None, from_number="test")
    # Meta refused: the turn carries on as an unpaid reply would, and nothing is charged.
    run(turns._deliver(turn, outcome, reply, None, None))
    assert live_db.get(CreditWallet, user.id).balance == 200
    assert not live_db.scalars(select(Tx).where(Tx.kind == "charge"))
    sent = []
    def accept(_, text):
        assert live_db.get(CreditWallet, user.id).balance == 200
        sent.append(text)
        return "wamid"

    turn.send_fn = accept
    run(turns._deliver(turn, outcome, reply, None, None))
    assert sent[0].endswith("◈ 1.00 credits used · 199.00 left")
    assert live_db.get(CreditWallet, user.id).balance == 199
    with pytest.raises(credits.DuplicateRequest):
        run(credits.start(user.id, "whatsapp", key=key))


def test_modes_and_guests(live_db, monkeypatch):  # noqa: F811
    user = live_db.user()
    guest = live_db.user(preferences={"guest": True})
    with pytest.raises(credits.CreditError):
        run(credits.start(guest.id, "web"))
    monkeypatch.setenv("CREDITS_MODE", "off")
    assert run(credits.start(user.id, "web")) is None
    assert not live_db.scalars(select(CreditWallet))
    monkeypatch.setenv("CREDITS_MODE", "shadow")
    req = run(credits.start(user.id, "web"))
    record(req)
    assert run(credits.finish(req)) is None
    monkeypatch.setenv("CREDITS_PREVIEW_USER_ID", str(user.id))
    assert run(credits.finish(req))["preview"]
    assert live_db.get(CreditWallet, user.id).balance == 200


def test_topup_preview_confirmation_repeat_and_merge(live_db, monkeypatch, tmp_path, capsys):  # noqa: F811
    user = live_db.user(phone_number="+12025550110", email="hidden@example.com")
    target = live_db.user()
    for person in (user, target):
        run(credits.start(person.id, "web"))
    audit = tmp_path / "log.md"
    monkeypatch.setattr(top_up_credits, "ACCESS_LOG", audit)

    def topup(uid, amount="50"):
        run(top_up_credits.run(uid, Decimal(amount), "help", "ref-1"))

    for uid in [uuid4(), live_db.user(preferences={"guest": True}).id, live_db.user(status=UserStatus.DELETED).id]:
        with pytest.raises(ValueError):
            topup(uid)
    monkeypatch.setattr("builtins.input", lambda _: "")
    topup(user.id)
    assert live_db.get(CreditWallet, user.id).balance == 200
    output = capsys.readouterr().out
    assert user.phone_number not in output and user.email not in output and "250" in output
    monkeypatch.setattr("builtins.input", lambda _: "ref-1")
    topup(user.id)
    topup(user.id)
    assert audit.read_text().count("Added 50 credits") == 1
    with pytest.raises(ValueError):
        topup(target.id)
    assert live_db.get(CreditWallet, user.id).balance == 250

    async def merge():
        async with db_manager.session() as session:
            await credits.merge_credit(session, user.id, target.id)

    run(merge())
    assert live_db.get(CreditWallet, target.id).balance == 250


def test_web_expert_card_is_free_and_failures_never_charge(live_db, client, monkeypatch):  # noqa: F811
    user = live_db.user()
    sign_in(client, user.id)
    success = False

    async def provider(*args):
        record(billing.current())
        return {"credits_ok": success, "messages": [{"text": "reply"}], "recommend_expert": success}

    async def suggest(*args):
        assert billing.current() is None
        return

    monkeypatch.setattr(chat, "_call", provider)
    monkeypatch.setattr(chat.expert_cards, "suggest", suggest)
    assert "credits" not in client.post("/api/chat/messages", json={"text": "test"}).json()
    assert live_db.get(CreditWallet, user.id).balance == 200
    success = True
    assert client.post("/api/chat/messages", json={"text": "test"}).json()["credits"]["used"] == "1.00"
    assert live_db.get(CreditWallet, user.id).balance == 199


def test_late_expert_grant_after_off_mode(live_db, monkeypatch):  # noqa: F811
    from wi_common.db.models import Expert

    user = live_db.user()
    run(credits.start(user.id, "web"))
    monkeypatch.setenv("CREDITS_MODE", "off")
    live_db.add(Expert(user_id=user.id, market="US", lifecycle="silver"))
    monkeypatch.setenv("CREDITS_MODE", "on")
    run(credits.start(user.id, "web"))
    run(credits.start(user.id, "web"))
    assert live_db.get(CreditWallet, user.id).balance == 500


def test_shadow_over_limit_continues_and_measures(live_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CREDITS_MODE", "shadow")
    uid = live_db.user().id
    req = run(credits.start(uid, "web"))
    record(req, ".25")
    with billing.charged_to(req):
        budget.ensure_within_budget()
        budget.ensure_within_budget()
    record(req, ".03")
    run(credits.finish(req))
    [row] = live_db.scalars(select(Tx).where(Tx.kind == "charge"))
    assert row.credits == 0 and row.cost_usd == Decimal(".28")
    assert req.limit_logged and not req.blocked
    assert live_db.get(CreditWallet, uid).balance == 200


def test_shadow_accounting_outage(monkeypatch):
    async def unavailable(*args):
        raise RuntimeError

    monkeypatch.setenv("CREDITS_MODE", "shadow")
    monkeypatch.setattr(credits, "wallet", unavailable)
    monkeypatch.setattr(db_manager, "session", lambda: unavailable_context())

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def unavailable_context():
        yield None

    assert run(credits.start(uuid4(), "web")) is None
    monkeypatch.setenv("DATABASE_URL", "unused")
    monkeypatch.setattr(budget, "spent_today", lambda: 1 / 0)
    with billing.charged_to(billing.CreditRequest.new(uuid4(), "web")):
        budget.ensure_within_budget()


def test_savepoint_protects_work_and_history_is_private(live_db, monkeypatch):  # noqa: F811
    uid = live_db.user().id
    req = run(credits.start(uid, "web"))
    record(req)
    shown = run(credits.finish(req))
    from wi_super_root.agent.memory.chat import messages, window

    with billing.charged_to(req):
        question = messages.user_message("test")
    exchange = window.exchanges([question, messages.assistant_message("answer")])[-1]
    assert exchange.request_id == str(req.request_id)
    positions = {exchange.request_id: 2}
    assert run(credits.history(uid, positions)) == {2: shown}
    assert run(credits.history(uuid4(), positions)) == {}

    async def broken(session, request):
        from sqlalchemy import text

        await session.execute(text("SELECT 1/0"))

    async def save():
        async with db_manager.session() as session:
            await credits.top_up(session, uid, Decimal(2), "savepoint", "example")
            await credits.save_charge(session, req)

    monkeypatch.setattr(credits, "charge", broken)
    run(save())
    assert live_db.get(CreditWallet, uid).balance == 201


def test_task_and_daily_refusals_are_distinct(monkeypatch):
    from wi_super_root.whatsapp import turns

    req = billing.CreditRequest.new(uuid4(), "web")
    req.spent = Decimal(25)
    monkeypatch.setenv("DATABASE_URL", "unused")
    monkeypatch.setattr(budget, "spent_today", lambda: 10)
    with billing.charged_to(req), pytest.raises(budget.TaskLimitReached):
        budget.ensure_within_budget()
    outcome = turns._Outcome()
    turns._apply_refusal(outcome, req)
    assert outcome.answer == budget.TASK_MESSAGE and not run(credits.finish(req))
    req = billing.CreditRequest.new(uuid4(), "whatsapp")
    with billing.charged_to(req), pytest.raises(budget.LLMBudgetExceeded):
        budget.ensure_within_budget()
    turns._apply_refusal(outcome, req)
    assert outcome.answer == budget.DAILY_MESSAGE and not run(credits.finish(req))

def test_admin_can_fund_an_uninitialized_wallet_with_mode_off(live_db, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("CREDITS_MODE", "off")
    uid = live_db.user().id
    monkeypatch.setattr(top_up_credits, "ACCESS_LOG", tmp_path / "audit")
    monkeypatch.setattr("builtins.input", lambda _: "")
    run(top_up_credits.run(uid, Decimal(10), "support", "new-wallet"))
    assert live_db.get(CreditWallet, uid) is None
    monkeypatch.setattr("builtins.input", lambda _: "new-wallet")
    run(top_up_credits.run(uid, Decimal(10), "support", "new-wallet"))
    assert live_db.get(CreditWallet, uid).balance == 210


def test_one_account_is_on_while_wi_is_in_shadow(live_db, monkeypatch):  # noqa: F811
    # Owner, 2027-01-01: a live test on one account; everyone else stays in shadow.
    enforced, other = live_db.user(), live_db.user()
    monkeypatch.setenv("CREDITS_MODE", "shadow")
    monkeypatch.setenv("CREDITS_ON_USER_IDS", f" {str(enforced.id).upper()} ")
    for user in (enforced, other):
        req = run(credits.start(user.id, "web"))
        record(req)
        receipt = run(credits.finish(req))
        assert (receipt is not None and not receipt.get("preview")) if user is enforced else receipt is None
    assert live_db.get(CreditWallet, enforced.id).balance == 199
    assert live_db.get(CreditWallet, other.id).balance == 200
    # The 25-credit task limit stops only the enforced account.
    for user, stops in ((enforced, True), (other, False)):
        req = run(credits.start(user.id, "web"))
        record(req, ".25")
        with billing.charged_to(req):
            if stops:
                with pytest.raises(budget.TaskLimitReached):
                    budget.ensure_within_budget()
            else:
                budget.ensure_within_budget()
    # An empty wallet refuses only the enforced account.
    live_db.sql("UPDATE credit_wallets SET balance = 0")
    with pytest.raises(credits.CreditError):
        run(credits.start(enforced.id, "web"))
    assert run(credits.start(other.id, "web")) is not None
