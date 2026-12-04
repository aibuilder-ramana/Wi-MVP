"""whatsapp/turns.py: who gets the agent (disabled number, unknown number with
and without WhatsApp onboarding, signed-in user), what is sent back (chunked
text, buttons with a text fallback, the generic apology on failure), what is
recorded for monitoring, and the demo-only recommendation carousels
(including the LinkedIn connect replay). The agent graph, Meta and the
recommendation sources are faked."""
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import select

from wi_super_root.agent.tools.answers.clarify.in_answer import CLARIFY_ARTIFACT_KIND
from wi_super_root.agent.tools.user.linkedin_tool import LINKEDIN_ARTIFACT_KIND
from wi_super_root.demo.result import RecommendationResult
from wi_super_root.tests._pg import bound_database, needs_db
from wi_super_root.whatsapp import turns as pipeline
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

PHONE = "14155550100"


class Flags:
    def __init__(self):
        self.agent_enabled = True
        self.onboarding = False
        self.demo = False
        self.nudges_plumbing_enabled = False
        self.chunked_delivery_enabled = False
        self.criticality_mode = "off"
        self.criticality_show_score = False

    def agent_enabled_for(self, phone):
        return self.agent_enabled

    def whatsapp_onboarding_enabled_for(self, phone):
        return self.onboarding

    def is_demo_phone(self, phone):
        return self.demo

    def criticality_mode_for(self, phone):
        return self.criticality_mode if self.demo else "off"


@pytest.fixture
def world(monkeypatch):
    flags = Flags()
    state = SimpleNamespace(
        flags=flags, user=SimpleNamespace(id=uuid.uuid4(), phone_number="+" + PHONE),
        reply=AgentReply.from_text("the answer"), agent_calls=[], events=[], sent=[], buttons=[],
        button_result="wamid.b", presignup=[], touched=[], disclosed=[], recs=[], rec_queries=[],
        checkpoint=[], carousels=[], users_words=[],
    )

    async def get_user(phone):
        return state.user

    async def agent(user_id, from_number, body, inbound_message_id=None):
        state.agent_calls.append((body, inbound_message_id))
        if isinstance(state.reply, Exception):
            raise state.reply
        return state.reply

    async def record(from_number, body, status, duration_ms, error_message, user_id=None):
        state.events.append(SimpleNamespace(status=status, error=error_message, user_id=user_id, body=body))

    async def presignup(from_number, body, profile_name):
        state.presignup.append((from_number, body, profile_name))
        return "welcome!"

    async def touch(user_id):
        state.touched.append(user_id)

    async def disclose(user_id, from_number, send_fn):
        state.disclosed.append(user_id)

    async def recommend(user_id, query, users_words=None):
        state.rec_queries.append(query)
        state.users_words.append(users_words)
        return state.recs

    class Graph:
        async def aget_state(self, config):
            assert config == {"configurable": {"thread_id": str(state.user.id)}}
            return SimpleNamespace(values={"messages": state.checkpoint})

    async def instant(_):
        return None

    monkeypatch.setattr(pipeline, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))
    monkeypatch.setattr(pipeline, "get_user_by_phone", get_user)
    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    monkeypatch.setattr(pipeline, "_record_agent_event", record)
    monkeypatch.setattr(pipeline, "handle_presignup", presignup)
    monkeypatch.setattr(pipeline, "touch_nudge_window", touch)
    monkeypatch.setattr(pipeline, "send_pending_nudge_disclosures", disclose)
    monkeypatch.setattr(pipeline, "compute_demo_recommendation", recommend)
    monkeypatch.setattr(pipeline, "get_agent_graph", lambda: Graph())
    monkeypatch.setattr(pipeline.asyncio, "sleep", instant)
    return state


def send(world):
    return lambda to, body: world.sent.append(body) or f"wamid.{len(world.sent)}"


def send_buttons(world):
    def _send(to, body, buttons):
        world.buttons.append((body, buttons))
        return world.button_result
    return _send


async def answer(world, body="hi", **kwargs):
    await pipeline._answer_via_agent(PHONE, body, send(world), send_buttons_fn=send_buttons(world), **kwargs)


# --- who gets the agent ------------------------------------------------------------

async def test_a_number_not_enabled_for_the_agent_is_told_so(world):
    world.flags.agent_enabled = False
    await answer(world)
    assert world.sent == [pipeline.NOT_YET_AVAILABLE_MESSAGE]
    assert world.events[0].status == "AGENT_DISABLED" and world.agent_calls == []


async def test_an_unknown_number_without_onboarding_gets_the_not_linked_message(world):
    world.user = None
    await answer(world)
    assert world.events[0].status == "NOT_LINKED"
    assert len(world.sent) == 1 and world.presignup == [] and world.agent_calls == []


async def test_an_unknown_number_with_onboarding_goes_through_presignup(world):
    world.user = None
    world.flags.onboarding = True
    await answer(world, body="hello", profile_name="Asha")
    assert world.presignup == [(PHONE, "hello", "Asha")]
    assert world.sent == ["welcome!"] and world.events[0].status == "PRESIGNUP"


async def test_presignup_that_already_sent_the_welcome_template_sends_nothing_more(world, monkeypatch):
    world.user = None
    world.flags.onboarding = True

    async def silent(*_):
        return ""

    monkeypatch.setattr(pipeline, "handle_presignup", silent)
    await answer(world)
    assert world.sent == []


async def test_a_signed_in_user_gets_the_agents_answer_and_success_is_recorded(world):
    await answer(world, body="what's on today?", message_id="wamid.in")
    assert world.agent_calls == [("what's on today?", "wamid.in")]
    assert world.sent == ["the answer"]
    event, = world.events
    assert (event.status, event.error, event.user_id) == ("SUCCESS", None, world.user.id)
    assert world.touched == [] and world.disclosed == []


async def test_with_nudges_plumbing_the_window_is_touched_and_disclosures_sent_first(world):
    world.flags.nudges_plumbing_enabled = True
    await answer(world)
    assert world.touched == [world.user.id] and world.disclosed == [world.user.id]


async def test_an_agent_failure_sends_the_apology_and_records_the_error(world):
    world.reply = RuntimeError("model exploded")
    await answer(world)
    assert world.sent == [pipeline.SOMETHING_WENT_WRONG]
    assert world.events[0].status == "FAILED" and world.events[0].error == "RuntimeError: model exploded"


# --- sending -----------------------------------------------------------------------

async def test_a_reply_with_buttons_goes_out_as_one_interactive_message(world):
    buttons = [{"id": "y", "title": "Yes"}]
    world.reply = AgentReply([OutboundMessage("Set it?", buttons), OutboundMessage("Also this.")])
    confirmed = []

    async def confirm(wamid):
        confirmed.append(wamid)

    await answer(world, confirm_delivery_fn=confirm)
    assert world.buttons == [("Set it?", buttons)]
    assert world.sent == ["Also this."]
    # Unchunked text is a single send with nothing after it to hold back, so
    # only the interactive message is confirmed.
    assert confirmed == ["wamid.b"]


async def test_a_failed_buttons_send_still_delivers_the_text(world):
    world.reply = AgentReply([OutboundMessage("Set it?", [{"id": "y", "title": "Yes"}])])
    world.button_result = None
    await answer(world)
    assert world.sent == ["Set it?"]


async def test_buttons_without_a_buttons_sender_are_sent_as_text(world):
    world.reply = AgentReply([OutboundMessage("Set it?", [{"id": "y", "title": "Yes"}])])
    await pipeline._answer_via_agent(PHONE, "hi", send(world))
    assert world.sent == ["Set it?"]


async def test_a_reply_that_fits_goes_as_one_message(world):
    """It used to be one WhatsApp message per paragraph: a short answer
    arrived as three pings."""
    world.flags.chunked_delivery_enabled = True
    world.reply = AgentReply.from_text("one\n\ntwo\n\nthree\n\nfour")
    await answer(world)
    assert world.sent == ["one\n\ntwo\n\nthree\n\nfour"]


async def test_a_long_reply_is_split_between_sections(world):
    world.flags.chunked_delivery_enabled = True
    sections = [f"*Section {i}*\n" + "word " * 600 for i in range(3)]      # ~3,000 characters each
    world.reply = AgentReply.from_text("\n\n".join(sections))
    await answer(world)
    assert len(world.sent) == 3 and [m.split("\n")[0] for m in world.sent] == ["*Section 0*", "*Section 1*", "*Section 2*"]


async def test_chunked_delivery_waits_for_each_part_to_be_confirmed(world):
    world.flags.chunked_delivery_enabled = True
    world.reply = AgentReply.from_text("a" * 3000 + "\n\n" + "b" * 3000)
    confirmed = []

    async def confirm(wamid):
        confirmed.append(wamid)

    await answer(world, confirm_delivery_fn=confirm)
    assert confirmed == ["wamid.1", "wamid.2"]


async def test_with_chunking_off_a_reply_over_the_whatsapp_limit_is_still_split(world):
    world.flags.chunked_delivery_enabled = False
    world.reply = AgentReply.from_text("a" * 3000 + "\n\n" + "b" * 3000)
    await answer(world)
    assert [len(m) for m in world.sent] == [3000, 3000]


# --- demo recommendations -------------------------------------------------------------

def _people(n):
    return [{"person": SimpleNamespace(name=f"P{i}")} for i in range(n)]


async def test_a_demo_phone_gets_circle_and_expert_carousels_after_the_answer(world):
    world.flags.demo = True
    world.recs = [
        RecommendationResult(addendum="x", kind="circle_people", finalists=_people(2)),
        RecommendationResult(addendum="y", kind="expert", candidates=[{"token": "t"}]),
        RecommendationResult(addendum="z", kind="circle_external"),         # no carousel for these
        RecommendationResult(addendum="w", kind="circle_people", finalists=_people(1)),
    ]
    order = []

    async def circle(to, data, body):
        order.append(("circle", len(data), body, list(world.sent)))

    async def expert(to, data, body):
        order.append(("expert", data, body))

    await answer(world, body="who knows visas?", send_carousel_fn=circle, send_expert_carousel_fn=expert)
    assert world.rec_queries == ["who knows visas?"]
    assert order == [("circle", 2, "who knows visas?", ["the answer"]), ("expert", [{"token": "t"}], "who knows visas?")]


async def test_the_expert_gets_the_question_as_the_user_typed_it(world):
    from wi_super_root.agent.clarify_first import pending as clarify_pending
    from wi_super_root.agent.clarify_first import router as clarify_router

    world.flags.demo = True
    asked = clarify_pending.clarify_message("Which city in Thailand?", "can you recommend some hotels that i can book.", "m1")
    world.checkpoint = [
        HumanMessage("can you recommend some hotels that i can book."), asked,
        HumanMessage(clarify_router.answered_note("can you recommend some hotels that i can book.") + " bangkok, kosamui and phuket"),
        AIMessage("Here are hotels..."),
    ]
    await answer(world, body="bangkok, kosamui and phuket")
    assert world.rec_queries == ["bangkok, kosamui and phuket"]          # Circle and the score are unchanged
    assert world.users_words == ["can you recommend some hotels that i can book.\nbangkok, kosamui and phuket"]


async def test_a_message_that_answered_nothing_is_its_own_words(world):
    world.flags.demo = True
    world.checkpoint = [HumanMessage("i am looking for a child care specialist"), AIMessage("Here's how...")]
    await answer(world, body="i am looking for a child care specialist")
    assert world.users_words == ["i am looking for a child care specialist"]


async def test_a_failing_carousel_send_does_not_stop_the_next_one(world):
    world.flags.demo = True
    world.recs = [RecommendationResult(addendum="x", kind="circle_people", finalists=_people(2)),
                  RecommendationResult(addendum="y", kind="expert", candidates=[{"token": "t"}])]
    sent = []

    async def circle(*_):
        raise RuntimeError("meta down")

    async def expert(to, data, body):
        sent.append("expert")

    await answer(world, send_carousel_fn=circle, send_expert_carousel_fn=expert)
    assert sent == ["expert"] and world.sent == ["the answer"]


async def test_no_carousel_when_career_context_just_sent_the_linkedin_prompt(world):
    world.flags.demo = True
    world.checkpoint = [
        HumanMessage("help me with my resume"),
        ToolMessage("", name="career_context", tool_call_id="1", artifact={"kind": LINKEDIN_ARTIFACT_KIND, "text": ""}),
        AIMessage(""),
    ]
    await answer(world)
    assert world.rec_queries == []


async def test_no_carousel_with_clarifying_questions_from_get_answer(world):
    """The expert card waits for the answer that follows the user's reply."""
    world.flags.demo = True
    world.checkpoint = [
        HumanMessage("plan a holiday for my family"),
        ToolMessage("q", name="get_answer", tool_call_id="1",
                    artifact={"kind": CLARIFY_ARTIFACT_KIND, "text": "1. Where?", "topic": "trip"}),
        AIMessage(""),
    ]
    await answer(world, body="plan a holiday for my family")
    assert world.rec_queries == []


async def test_after_research_the_card_is_for_the_question_researched_not_the_reply(world):
    world.flags.demo = True
    world.checkpoint = [
        HumanMessage("Kerala, 4 days"),
        ToolMessage("plan", name="get_answer", tool_call_id="1",
                    artifact={"kind": "research", "text": "plan", "question": "Plan a 4-day family trip to Kerala"}),
        AIMessage(""),
    ]
    await answer(world, body="Kerala, 4 days")
    assert world.rec_queries == ["Plan a 4-day family trip to Kerala"]


async def test_connecting_linkedin_replays_the_earlier_career_question(world):
    world.flags.demo = True
    world.checkpoint = [
        HumanMessage("what roles suit me?"), AIMessage("send me your LinkedIn"),
        HumanMessage("linkedin.com/in/asha"),
        ToolMessage("Saved", name="connect_linkedin", tool_call_id="1"), AIMessage("Saved"),
    ]
    await answer(world, body="linkedin.com/in/asha")
    assert [body for body, _ in world.agent_calls] == ["linkedin.com/in/asha", "what roles suit me?"]
    assert world.rec_queries == ["what roles suit me?"]


async def test_connecting_linkedin_with_no_earlier_question_skips_the_carousel(world):
    world.flags.demo = True
    world.checkpoint = [HumanMessage("linkedin.com/in/asha"), ToolMessage("Saved", name="connect_linkedin", tool_call_id="1")]
    await answer(world)
    assert len(world.agent_calls) == 1 and world.rec_queries == []


async def test_a_turn_with_no_tool_call_still_recommends(world):
    world.flags.demo = True
    world.checkpoint = [ToolMessage("old", name="x", tool_call_id="0"), HumanMessage("hi"), AIMessage("hello")]
    await answer(world, body="hi")
    assert world.rec_queries == ["hi"]


async def test_an_empty_checkpoint_has_no_last_tool_or_previous_question(world, monkeypatch):
    class Empty:
        async def aget_state(self, config):
            return SimpleNamespace(values={})

    monkeypatch.setattr(pipeline, "get_agent_graph", lambda: Empty())
    assert await pipeline._last_tool_message(world.user.id) == (None, None)
    assert await pipeline._previous_human_message(world.user.id) is None


async def test_a_checkpoint_with_no_human_message_has_no_last_tool(world):
    world.checkpoint = [AIMessage("x")]
    assert await pipeline._last_tool_message(world.user.id) == (None, None)


async def test_a_non_text_previous_question_is_stringified(world):
    world.checkpoint = [HumanMessage([{"type": "text", "text": "q"}]), HumanMessage("now")]
    assert await pipeline._previous_human_message(world.user.id) == str([{"type": "text", "text": "q"}])


# --- reminder disclosures and the nudge window ---------------------------------------

async def test_only_successfully_sent_disclosures_are_marked(monkeypatch):
    marked = []
    items = [SimpleNamespace(text="missed A", occurrence_id=1), SimpleNamespace(text="missed B", occurrence_id=2)]

    async def pending(user_id):
        return items

    async def mark(ids):
        marked.append(ids)

    monkeypatch.setattr(pipeline.nudges_service, "pending_disclosures", pending)
    monkeypatch.setattr(pipeline.nudges_service, "mark_disclosed", mark)
    await pipeline.send_pending_nudge_disclosures(uuid.uuid4(), PHONE, lambda to, text: "wamid" if "A" in text else None)
    assert marked == [[1]]


async def test_disclosure_and_window_failures_never_raise(monkeypatch):
    async def boom(*_):
        raise RuntimeError("db down")

    monkeypatch.setattr(pipeline.nudges_service, "pending_disclosures", boom)
    monkeypatch.setattr(pipeline.nudges_service, "touch_inbound", boom)
    await pipeline.send_pending_nudge_disclosures(uuid.uuid4(), PHONE, lambda *a: "w")
    await pipeline.touch_nudge_window(uuid.uuid4())


async def test_nothing_to_disclose_marks_nothing(monkeypatch):
    async def none(user_id):
        return []

    async def mark(ids):
        raise AssertionError("nothing should be marked")

    monkeypatch.setattr(pipeline.nudges_service, "pending_disclosures", none)
    monkeypatch.setattr(pipeline.nudges_service, "mark_disclosed", mark)
    await pipeline.send_pending_nudge_disclosures(uuid.uuid4(), PHONE, lambda *a: "w")


async def test_window_touch_records_the_inbound(monkeypatch):
    touched = []

    async def touch(user_id):
        touched.append(user_id)

    monkeypatch.setattr(pipeline.nudges_service, "touch_inbound", touch)
    uid = uuid.uuid4()
    await pipeline.touch_nudge_window(uid)
    assert touched == [uid]


# --- the monitoring record ----------------------------------------------------------------

@pytest_asyncio.fixture
async def db():
    from wi_common.db.models import QueryEvent

    async with bound_database(QueryEvent) as manager:
        yield manager


@needs_db
async def test_the_query_event_is_written_with_previews_truncated(db):
    from wi_common.db.models import QueryEvent

    await pipeline._record_agent_event(PHONE, "q" * 500, "FAILED", 1234, "E" * 5000)
    async with db.session() as session:
        event = (await session.execute(select(QueryEvent))).scalars().one()
    assert event.phone_number == PHONE and event.status == "FAILED" and event.duration_ms == 1234
    assert len(event.question_preview) == 200 and len(event.error_message) == 2000 and event.user_id is None


async def test_a_failure_to_record_the_event_is_swallowed(monkeypatch):
    def broken():
        raise RuntimeError("no database")

    monkeypatch.setattr(pipeline.db_manager, "session", broken)
    await pipeline._record_agent_event(PHONE, "hi", "SUCCESS", 1, None)
