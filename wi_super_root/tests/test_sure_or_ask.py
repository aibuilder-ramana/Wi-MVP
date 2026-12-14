"""Sure, or ask (agent/reply/handle.py, docs/agent/AGENT_ISSUES.md W-021).

A typed reply is acted on only when the reply router is at least
SURE_ENOUGH (90) sure of its whole reading. Below that - or when it can't
tell which item, or answer from new, or the item it picked timed out - Wi
asks: every waiting item as a button (a list when there are more than
two) and [Something new]. Every waiting item is a candidate, those that
timed out too: there is no time window. A swipe-reply to an item's
message goes straight to that item. Fake store, no model calls."""
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.reply import handle as reply_handle
from wi_super_root.agent.reply import router as confirm
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.tests._pg import add_user, bound_database, needs_db
from wi_super_root.tests.test_open_items import CONFIG, USER, agent, store  # noqa: F401 - fixtures
from wi_super_root.whatsapp import inbox, send
from wi_super_root.whatsapp import turns as pipeline
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

REAL_REMEMBER_SENT = open_items.remember_sent      # conftest stubs it for every test


def _emails(store, *names):
    return [store.add("send_email", {"to": f"{name}@x.test", "subject": name.capitalize()}) for name in names]


def _no_carry_out(monkeypatch):
    done = []

    async def carry_out(config, item="", answer="y"):
        done.append(item)
        return "Sent.", None

    monkeypatch.setattr(reply_handle.drafts, "carry_out", carry_out)
    return done


# --- the rule: 90 or more, act; less, ask ------------------------------------------------------

async def test_a_sure_yes_is_carried_out(store, monkeypatch):
    done = _no_carry_out(monkeypatch)
    (ravi,) = _emails(store, "ravi")
    decision = confirm.Decision("answer", pending.ref(ravi), "y", sure=96)
    plan = await reply_handle.for_decision(decision, pending.as_items([ravi]), USER, CONFIG, "yes")
    assert done == [pending.ref(ravi)] and plan.reply.text == "Sent."


async def test_a_yes_the_router_is_not_sure_of_asks_with_every_item_and_something_new(store, monkeypatch):
    done = _no_carry_out(monkeypatch)
    ravi, asha = _emails(store, "ravi", "asha")
    items = pending.as_items([asha, ravi])
    decision = confirm.Decision("answer", pending.ref(ravi), "y", sure=70)
    plan = await reply_handle.for_decision(decision, items, USER, CONFIG, "yes")
    assert done == []                                                   # nothing sent on a guess
    assert [b["title"] for b in plan.reply.messages[0].buttons] == ["Email to ravi@x.test", "Email to asha@x.test",
                                                                      "Something new"]   # its guess first
    pick = next(r for r in store.rows if r.kind == pending.REPLY_PICK_KIND)
    assert pick.payload["top"] == pending.ref(ravi) and pick.payload["reason"] == "not_sure" and pick.payload["sure"] == 70
    assert plan.reply.text.startswith('Just checking - is "yes" about one of these, or something new?')


async def test_a_new_request_the_router_is_not_sure_of_asks_too(store):
    (ravi,) = _emails(store, "ravi")
    plan = await reply_handle.for_decision(confirm.Decision("new", sure=60), pending.as_items([ravi]), USER, CONFIG,
                                           "tell him I'm late")
    assert [b["title"] for b in plan.reply.messages[0].buttons] == ["Email to ravi@x.test", "Something new"]


async def test_a_sure_new_request_goes_to_the_agent(store):
    (ravi,) = _emails(store, "ravi")
    plan = await reply_handle.for_decision(confirm.Decision("new", sure=97), pending.as_items([ravi]), USER, CONFIG,
                                           "what's the weather?")
    assert plan.agent_runs and plan.reply is None


async def test_thanks_and_rubbish_never_ask(store):
    (ravi,) = _emails(store, "ravi")
    items = pending.as_items([ravi])
    for decision in (confirm.Decision("ack", reply="Anytime!", sure=40), confirm.Decision("rubbish", sure=30)):
        plan = await reply_handle.for_decision(decision, items, USER, CONFIG, "ok")
        assert plan.tool in ("ack", "rubbish")


async def test_with_nothing_waiting_nothing_is_asked(store):
    plan = await reply_handle.for_decision(confirm.Decision("new", sure=50), [], USER, CONFIG, "hello there")
    assert plan.agent_runs


async def test_one_item_and_the_routers_answer_keeps_the_two_button_check(store):
    email = store.add(pending.AWAITING_KIND, {"tool": "draft_send_email", "question": "What should the email say?"})
    decision = confirm.Decision("answer", pending.ref(email), pending.DETAILS_ANSWER, sure=55)
    plan = await reply_handle.for_decision(decision, pending.as_items([email]), USER, CONFIG, "i have acne")
    assert [b["title"] for b in plan.reply.messages[0].buttons] == ["For the email", "Something new"]


# --- every waiting item, timed out or not --------------------------------------------------------

async def test_an_item_that_timed_out_is_never_answered_without_asking(store, monkeypatch):
    done = _no_carry_out(monkeypatch)
    (ravi,) = _emails(store, "ravi")
    ravi.expires_at = datetime.now(UTC) - timedelta(days=2)
    items = pending.as_items([ravi])
    assert items[0].timed_out
    plan = await reply_handle.for_decision(confirm.Decision("answer", pending.ref(ravi), "y", sure=99), items, USER, CONFIG,
                                           "yes send it")
    assert done == [] and plan.tool == "check"            # [For that] reopens it (find_for_tap)


def test_the_router_reads_timed_out_items_marked_and_says_how_sure_it_is():
    late = pending.Item("aaaa1111", "an email to Ravi", pending.YES_NO, timed_out=True)
    assert "item aaaa1111 (timed out" in confirm._items_text([late])
    assert '"sure"' in confirm._PROMPT and confirm._FORMAT["json_schema"]["schema"]["required"][-1] == "sure"
    raw = {"decision": "answer", "answers": [{"item": "aaaa1111", "answer": "y", "words": "yes", "request": ""}],
           "rest": "", "reply": ""}
    assert confirm.parse(json.dumps({**raw, "sure": 72}), [late], "yes").sure == 72
    assert confirm.parse(json.dumps({**raw, "sure": 250}), [late], "yes").sure == 100
    assert confirm.parse(json.dumps({**raw, "sure": "x"}), [late], "yes").sure == 0
    assert confirm.parse(json.dumps({"decision": "new", "answers": [], "rest": "", "reply": "", "sure": 64}), [late]).sure == 64


async def test_more_than_two_items_go_out_as_a_list_with_descriptions(store):
    rows = _emails(store, "ravi", "asha", "maya", "dev")
    plan = await reply_handle.for_decision(confirm.Decision("which"), pending.as_items(rows[::-1]), USER, CONFIG, "yes")
    buttons = plan.reply.messages[0].buttons
    assert len(buttons) == 5 and buttons[-1]["title"] == "Something new"
    assert all(len(b["title"]) <= 24 and len(b.get("description", "")) <= 72 for b in buttons)
    assert buttons[0]["description"].startswith("an email to dev@x.test")
    assert plan.reply.text.startswith("Which one do you mean?\n\n1. an email to dev@x.test")


async def test_at_most_nine_items_are_listed_and_the_rest_are_mentioned(store):
    rows = _emails(store, *(f"p{i}" for i in range(12)))
    plan = await reply_handle.for_decision(confirm.Decision("which"), pending.as_items(rows[::-1]), USER, CONFIG, "yes")
    assert len(plan.reply.messages[0].buttons) == 10 and "(and 3 older" in plan.reply.text


def test_every_kind_has_a_short_name():
    names = {
        "send_email": ({"to": "ravi@x.test"}, "Email to ravi@x.test"),
        "create_event": ({"summary": "Dentist"}, "Event: Dentist"),
        pending.AWAITING_KIND: ({"tool": "draft_send_email"}, "Your email"),
        pending.CLARIFY_KIND: ({"request": "best school"}, "Q: best school"),
        pending.PLAN_OFFER_KIND: ({"question": "learn guitar"}, "Plan: learn guitar"),
        "place_food_order": ({"restaurant_name": "Truffles"}, "Order: Truffles"),
    }
    for kind, (payload, title) in names.items():
        assert pending.title(SimpleNamespace(kind=kind, payload=payload)) == title


# --- the user picks ------------------------------------------------------------------------------

async def _asked(store, message="yes"):
    ravi, asha = _emails(store, "ravi", "asha")
    await reply_handle.for_decision(confirm.Decision("answer", pending.ref(ravi), "y", sure=60),
                                    pending.as_items([asha, ravi]), USER, CONFIG, message)
    return ravi, asha, next(r for r in store.rows if r.kind == pending.REPLY_PICK_KIND)


async def test_something_new_runs_the_saved_message_as_a_new_request(store):
    ravi, _, pick = await _asked(store, "tell ravi I'm late")
    plan = await reply_handle.for_tap(USER, pending.ref(pick), pending.NEW_THING_ANSWER, CONFIG)
    assert plan.agent_runs and plan.words == "tell ravi I'm late" and ravi.status == PendingActionStatus.PENDING


async def test_a_picked_draft_gets_the_answer_read_for_it_alone(store, monkeypatch):
    done = _no_carry_out(monkeypatch)
    ravi, asha, pick = await _asked(store)

    async def decide(message, recent, only, *, user_id):
        return confirm.Decision("answer", only[0].ref, "y", sure=40)       # not sure - but the user picked it

    monkeypatch.setattr(reply_handle.router, "decide", decide)
    plan = await reply_handle.for_tap(USER, pending.ref(pick), "pb", CONFIG)
    assert done == [pending.ref(asha)] and plan.words == "yes"


async def test_a_picked_question_takes_the_message_as_its_answer_even_if_it_reads_as_new(store, monkeypatch):
    email = store.add(pending.AWAITING_KIND, {"tool": "draft_send_email", "question": "What should the email say?"})
    (ravi,) = _emails(store, "ravi")
    await reply_handle.for_decision(confirm.Decision("new", sure=50), pending.as_items([ravi, email]), USER, CONFIG,
                                    "i have acne")
    pick = next(r for r in store.rows if r.kind == pending.REPLY_PICK_KIND)
    seen = {}

    async def decide(message, recent, only, *, user_id):
        return confirm.NEW

    async def answer(user_id, payload, reply, config):
        seen["reply"] = reply
        return "Draft ready - send it?", None

    monkeypatch.setattr(reply_handle.router, "decide", decide)
    monkeypatch.setattr(reply_handle.clarify, "answer", answer)
    code = pending.PICK_CODES[pick.payload["refs"].index(pending.ref(email))]
    plan = await reply_handle.for_tap(USER, pending.ref(pick), code, CONFIG)
    assert seen["reply"] == "i have acne" and plan.reply.text == "Draft ready - send it?"


async def test_a_picked_draft_that_reads_as_new_is_a_change_to_it(store, monkeypatch):
    ravi, _, pick = await _asked(store, "make it about the rent")

    async def decide(message, recent, only, *, user_id):
        return confirm.NEW

    monkeypatch.setattr(reply_handle.router, "decide", decide)
    plan = await reply_handle.for_tap(USER, pending.ref(pick), "pa", CONFIG)
    assert plan.replaces == pending.ref(ravi) and plan.agent_runs


async def test_a_picked_item_that_timed_out_is_opened_again(store, monkeypatch):
    done = _no_carry_out(monkeypatch)
    ravi, _, pick = await _asked(store)
    ravi.expires_at = datetime.now(UTC) - timedelta(hours=5)

    async def decide(message, recent, only, *, user_id):
        return confirm.Decision("answer", only[0].ref, "y")

    monkeypatch.setattr(reply_handle.router, "decide", decide)
    await reply_handle.for_tap(USER, pending.ref(pick), "pa", CONFIG)
    assert done == [pending.ref(ravi)] and ravi.expires_at > datetime.now(UTC)


# --- a swipe-reply goes to its item --------------------------------------------------------------

async def test_a_swipe_reply_to_an_items_message_goes_to_that_item(store, monkeypatch):
    done = _no_carry_out(monkeypatch)
    ravi, asha = _emails(store, "ravi", "asha")
    asha.payload["wamids"] = ["wamid.ASHA"]

    async def by_sent_message(user_id, wamid):
        return next((r for r in store.rows if wamid in (r.payload or {}).get("wamids", [])), None)

    async def decide(message, recent, only, *, user_id):
        assert [i.ref for i in only] == [pending.ref(asha)]
        return confirm.Decision("answer", only[0].ref, "y", sure=50)

    monkeypatch.setattr(open_items, "by_sent_message", by_sent_message)
    monkeypatch.setattr(reply_handle.router, "decide", decide)
    plan = await reply_handle.for_swipe(USER, "wamid.ASHA", "yes", CONFIG)
    assert done == [pending.ref(asha)] and plan.reply.text == "Sent."
    assert await reply_handle.for_swipe(USER, "wamid.OTHER", "yes", CONFIG) is None       # not an item's message
    asha.status = PendingActionStatus.EXECUTED
    assert await reply_handle.for_swipe(USER, "wamid.ASHA", "yes", CONFIG) is None        # done: read as usual


async def test_the_agent_entry_point_uses_the_swipe_before_the_router(agent, monkeypatch):
    seen = []

    async def for_swipe(user_id, wamid, message, config):
        seen.append(wamid)
        return reply_handle.Plan(reply=reply_handle._text("Sent."), tool="confirm_pending")

    monkeypatch.setattr(reply_handle, "for_swipe", for_swipe)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "yes", reply_to="wamid.X")
    assert seen == ["wamid.X"] and reply.text == "Sent." and agent.routed == []

    async def not_an_item(user_id, wamid, message, config):
        return None

    monkeypatch.setattr(reply_handle, "for_swipe", not_an_item)
    await graph_module.ainvoke_agent(USER, "910000000000", "what's the weather?", reply_to="wamid.Y")
    assert agent.routed == ["what's the weather?"]                   # read as usual


def test_the_quoted_message_id_comes_through_the_inbox():
    box = inbox.Inbox()
    first, second = inbox.Inbound("yes", "m1"), inbox.Inbound("send it", "m2", reply_to="wamid.Q")
    taken = inbox.Taken((first, second))
    assert taken.reply_to == "wamid.Q" and inbox.Taken((first,)).reply_to is None
    assert box is not None


def test_the_webhook_reads_the_quoted_message_id():
    from wi_super_root.whatsapp import webhook

    delivery = webhook._Delivery({"from": "1", "id": "m", "context": {"id": "wamid.Q"}}, [], None, True)
    assert delivery.reply_to == "wamid.Q"
    assert webhook._Delivery({"from": "1", "id": "m"}, [], None, True).reply_to is None


async def test_a_sent_buttons_message_is_remembered_on_its_items(monkeypatch):
    remembered = []

    async def remember_sent(buttons, wamid):
        remembered.append(([b["id"] for b in buttons], wamid))

    async def instant(_):
        return None

    monkeypatch.setattr(open_items, "remember_sent", remember_sent)
    monkeypatch.setattr(pipeline.asyncio, "sleep", instant)
    buttons = [open_items.button("0123abcd", "y", "Yes"), open_items.button("0123abcd", "n", "No")]
    await pipeline.send_agent_reply(lambda *a: "wamid.t", lambda *a: "wamid.B", "1555",
                                    AgentReply([OutboundMessage("Send it?", buttons)]))
    assert remembered == [(["oi:0123abcd:y", "oi:0123abcd:n"], "wamid.B")]


def test_more_than_three_choices_go_out_as_a_whatsapp_list(monkeypatch):
    calls = []
    fake = SimpleNamespace(send_list=lambda *a: calls.append(("list", a)) or send.Sent("w1"),
                           send_reply_buttons=lambda *a: calls.append(("buttons", a)) or send.Sent("w2"))
    monkeypatch.setattr(send, "_client", fake)
    rows = [{"id": f"oi:0123abcd:p{c}", "title": f"Item {c}", "description": "more"} for c in "abcd"]
    assert send.send_reply_buttons_message("1555", "Which?", rows) == "w1" and calls[-1][0] == "list"
    assert send.send_reply_buttons_message("1555", "Which?", rows[:3]) == "w2"
    assert calls[-1][1][2] == [{"id": r["id"], "title": r["title"]} for r in rows[:3]]   # buttons take no description


def test_the_list_request_fits_whatsapp(monkeypatch):
    from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig

    client = MetaWhatsAppClient(MetaWhatsAppConfig(access_token="t", phone_number_id="p"))
    sent = {}
    monkeypatch.setattr(client, "_post_checked", lambda payload: sent.update(payload) or "ok")
    rows = [{"id": "oi:0123abcd:pa", "title": "Email to ravi@x.test", "description": "x" * 100}]
    client.send_list("1555", "Which?", "Choose", rows)
    action = sent["interactive"]["action"]
    assert sent["interactive"]["type"] == "list" and action["button"] == "Choose"
    assert len(action["sections"][0]["rows"][0]["description"]) == 72


# --- in Postgres: what a typed reply can answer, and which message an item was in --------------------

@needs_db
async def test_every_unanswered_item_is_a_candidate_however_old_and_done_ones_are_not():
    async with bound_database(PendingAgentAction) as db:
        user_id = await add_user(db)
        now = datetime.now(UTC)

        async def add(kind, status, expires, **payload):
            async with db.session() as session:
                row = PendingAgentAction(user_id=user_id, kind=kind, payload=payload, status=status, expires_at=expires)
                session.add(row)
                await session.commit()
                return pending.ref(row)

        live = await add("send_email", PendingActionStatus.PENDING, now + timedelta(minutes=5), to="a@x.test")
        late = await add("send_email", PendingActionStatus.PENDING, now - timedelta(days=3), to="b@x.test")
        swept = await add("create_event", PendingActionStatus.EXPIRED, now - timedelta(days=9), timed_out=True)
        await add("send_email", PendingActionStatus.EXECUTED, now + timedelta(minutes=5))
        await add("send_email", PendingActionStatus.CANCELLED, now + timedelta(minutes=5))
        await add(pending.REPLY_PICK_KIND, PendingActionStatus.PENDING, now - timedelta(hours=1), message="yes")
        await add(pending.UNDO_EVENT_KIND, PendingActionStatus.PENDING, now - timedelta(hours=1))
        found = await pending.candidates(user_id)
        assert {pending.ref(r) for r in found} == {live, late, swept}
        assert {i.ref: i.timed_out for i in pending.as_items(found)} == {live: False, late: True, swept: True}


@needs_db
async def test_a_sent_message_id_finds_its_item(monkeypatch):
    monkeypatch.setattr(open_items, "remember_sent", REAL_REMEMBER_SENT)
    async with bound_database(PendingAgentAction) as db:
        user_id = await add_user(db)
        async with db.session() as session:
            row = PendingAgentAction(user_id=user_id, kind="send_email", payload={"to": "a@x.test"},
                                     status=PendingActionStatus.PENDING, expires_at=datetime.now(UTC) + timedelta(minutes=5))
            session.add(row)
            await session.commit()
            ref, row_id = pending.ref(row), row.id
        await open_items.remember_sent([open_items.button(ref, "y", "Yes"), {"id": "plain", "title": "x"}], "wamid.1")
        await open_items.remember_sent([open_items.button(ref, "n", "No")], "wamid.2")
        found = await open_items.by_sent_message(user_id, "wamid.1")
        assert found is not None and found.id == row_id and found.payload["wamids"] == ["wamid.1", "wamid.2"]
        assert await open_items.by_sent_message(user_id, "wamid.3") is None
        assert await open_items.by_sent_message(uuid.uuid4(), "wamid.1") is None      # never another user's


# --- a skipped item is offered back after the answer, at most twice --------------------------------

async def test_a_draft_skipped_for_something_new_is_offered_back_at_most_twice(store):
    (ravi,) = _emails(store, "ravi")
    items = pending.as_items([ravi])
    for _ in range(3):
        plan = await reply_handle.for_decision(confirm.Decision("new", sure=97), items, USER, CONFIG, "weather?")
        assert plan.agent_runs
    offers = [await open_items.resume_offer(USER) for _ in range(3)]
    assert offers[0] == ("Email to ravi@x.test is still waiting for your answer - want to finish it?",
                         [open_items.button(pending.ref(ravi), open_items.RESUME, "Finish it"),
                          open_items.button(pending.ref(ravi), open_items.DROP, "Drop it")])
    assert offers[1] is None                    # once per skip
    await reply_handle.for_decision(confirm.Decision("new", sure=97), items, USER, CONFIG, "and tomorrow?")
    assert await open_items.resume_offer(USER) is not None and ravi.payload["offers"] == 2
    await reply_handle.for_decision(confirm.Decision("new", sure=97), items, USER, CONFIG, "and friday?")
    assert await open_items.resume_offer(USER) is None                  # twice, then left alone


async def test_something_new_on_the_ask_also_offers_the_item_back(store):
    ravi, _, pick = await _asked(store, "what's the weather?")
    await reply_handle.for_tap(USER, pending.ref(pick), pending.NEW_THING_ANSWER, CONFIG)
    offer = await open_items.resume_offer(USER)
    assert offer is not None and offer[0].startswith("Email to asha@x.test")    # the newest one waiting


async def test_finish_it_on_a_draft_shows_it_again_with_its_buttons(store):
    (ravi,) = _emails(store, "ravi")
    plan = await reply_handle.for_tap(USER, pending.ref(ravi), open_items.RESUME, CONFIG)
    assert plan.reply.text.startswith("Still waiting: an email to ravi@x.test")
    assert [b["title"] for b in plan.reply.messages[0].buttons] == ["Yes", "No"]


async def test_undo_windows_and_wis_own_asks_are_never_offered_back(store):
    store.add(pending.UNDO_EVENT_KIND, {"summary": "Focus"})
    await reply_handle.for_decision(confirm.Decision("new", sure=97), [], USER, CONFIG, "hi")
    await open_items.mark_skipped(USER)
    assert await open_items.resume_offer(USER) is None
