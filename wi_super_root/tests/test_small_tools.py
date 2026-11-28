"""The smaller agent tools and helpers: connect_account, the LinkedIn tools,
find_people's flag/failure handling, web search, the confirmation classifier,
carousel card building, the Meta send wrappers, the chat-model factory, the
graph admin route and the server's own health / error handler / lifespan.
Every outside service (Meta, OpenAI/Anthropic, Neo4j, Kafka consumers,
PersonFinder, LinkedIn lookup) is faked."""
import asyncio
import uuid
from types import SimpleNamespace

import pytest

from wi_common.experts import EXPERTS
from wi_meta import Rejected, Sent
from wi_super_root.agent import llm as agent_llm
from wi_super_root.agent import server
from wi_super_root.agent.channel import carousel_cards as cards
from wi_super_root.agent.channel import graph_admin_api
from wi_super_root.agent.helpers import _confirmation_classifier as classifier
from wi_super_root.agent.helpers import meta_tool
from wi_super_root.agent.tools import connector_tool, linkedin_tool, personfinder_tool, search_tool

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER, "from_number": "14155550100"}}


async def run(tool, **kwargs):
    return await tool.coroutine(config=CONFIG, **kwargs)


# --- connect_account -----------------------------------------------------------------

@pytest.fixture
def connect(monkeypatch):
    state = SimpleNamespace(sent="I just sent you a button", links=[])

    async def send(user_id):
        return state.sent

    async def link(user_id):
        state.links.append(user_id)
        return "https://wi.test/connect/whatsapp/tok"

    monkeypatch.setattr(connector_tool, "send_connect_prompt", send)
    monkeypatch.setattr(connector_tool, "build_connect_link", link)
    return state


@pytest.mark.parametrize("provider", ["Google", " gmail ", "Google Calendar", "gcal"])
async def test_connecting_google_sends_the_template_and_says_nothing_more(connect, provider):
    content, artifact = await run(connector_tool.connect_account, provider=provider)
    assert content == "I just sent you a button"
    assert artifact == {"kind": "connect_prompt", "text": ""} and connect.links == []


async def test_a_failed_template_falls_back_to_a_link(connect):
    connect.sent = None
    content, artifact = await run(connector_tool.connect_account, provider="google")
    assert content.startswith("Connect here: https://wi.test/connect/whatsapp/tok")
    assert artifact["text"] == content and connect.links == [USER]


async def test_an_unsupported_provider_is_declined_without_a_link(connect):
    content, artifact = await run(connector_tool.connect_account, provider="Outlook")
    assert content.startswith("I can't connect Outlook yet") and artifact is None and connect.links == []


# --- LinkedIn tools -----------------------------------------------------------------------

@pytest.fixture
def li(monkeypatch):
    state = SimpleNamespace(stored=None, sent="", saved=[], profile=SimpleNamespace(found=True, name="Asha"))

    async def stored(user_id):
        return state.stored

    async def send(user_id):
        return state.sent

    async def save(user_id, url):
        state.saved.append(url)
        return state.profile

    monkeypatch.setattr(linkedin_tool, "get_stored_linkedin_context", stored)
    monkeypatch.setattr(linkedin_tool, "send_linkedin_connect_prompt", send)
    monkeypatch.setattr(linkedin_tool, "store_linkedin_profile", save)
    return state


async def test_career_context_returns_what_is_on_file(li):
    li.stored = "Name: Asha"
    assert await run(linkedin_tool.career_context) == ("Name: Asha", None)


async def test_career_context_with_nothing_on_file_sends_the_prompt(li):
    assert await run(linkedin_tool.career_context) == ("", {"kind": linkedin_tool.LINKEDIN_ARTIFACT_KIND, "text": ""})
    li.sent = None
    content, artifact = await run(linkedin_tool.career_context)
    assert "linkedin.com/in/me" in content and artifact["text"] == content


@pytest.mark.parametrize(("pasted", "stored_url"), [
    ("here you go: linkedin.com/in/asha-rao?utm_source=share", "https://linkedin.com/in/asha-rao?utm_source=share"),
    ("https://www.linkedin.com/in/asha", "https://www.linkedin.com/in/asha"),
    ("in.linkedin.com/in/asha", "https://in.linkedin.com/in/asha"),
    ("lnkd.in/abc123", "https://lnkd.in/abc123"),
])
async def test_a_pasted_linkedin_link_is_normalised_and_saved(li, pasted, stored_url):
    assert await run(linkedin_tool.connect_linkedin, linkedin_url=pasted) == "Saved your LinkedIn info for Asha."
    assert li.saved == [stored_url]


async def test_a_non_linkedin_link_is_rejected_without_a_lookup(li):
    reply = await run(linkedin_tool.connect_linkedin, linkedin_url="https://example.com/me")
    assert reply.startswith("That doesn't look like a LinkedIn profile link") and li.saved == []


async def test_a_profile_that_could_not_be_found_says_so(li):
    li.profile = SimpleNamespace(found=False, name=None)
    assert (await run(linkedin_tool.connect_linkedin, linkedin_url="linkedin.com/in/x")).startswith(
        "Got it, but I couldn't find anything")
    li.profile = SimpleNamespace(found=True, name=None)
    assert await run(linkedin_tool.connect_linkedin, linkedin_url="linkedin.com/in/x") == "Saved your LinkedIn info."


# --- find_people ------------------------------------------------------------------------------

@pytest.fixture
def finder(monkeypatch):
    state = SimpleNamespace(enabled=True, requests=[], error=None)

    flags = SimpleNamespace(personfinder_enabled_for=lambda phone: state.enabled)
    monkeypatch.setattr(personfinder_tool, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))

    async def find(user_id, request):
        state.requests.append((user_id, request))
        if state.error:
            raise state.error
        return personfinder_tool.FindPeopleResponse(status="no_match")

    monkeypatch.setattr(personfinder_tool, "run_personfinder", find)
    return state


async def test_find_people_is_unavailable_when_flagged_off(finder):
    finder.enabled = False
    result = await run(personfinder_tool.find_people, request="who knows tax?")
    assert result["status"] == "temporarily_unavailable" and finder.requests == []


async def test_find_people_clamps_the_result_count(finder):
    await run(personfinder_tool.find_people, request="who knows tax?", max_results=10)
    await run(personfinder_tool.find_people, request="who knows tax?", max_results=0)
    assert [r.max_results for _, r in finder.requests] == [3, 1]
    assert finder.requests[0][0] == USER


async def test_a_personfinder_failure_is_reported_as_unavailable(finder):
    finder.error = RuntimeError("graph down")
    assert (await run(personfinder_tool.find_people, request="x"))["status"] == "temporarily_unavailable"


async def test_web_search_sends_the_users_local_date_place_and_recent_words(monkeypatch):
    user_id = uuid.uuid4()
    seen = {}

    async def answer(query, *, user_id, today=None, about_user=""):
        seen.update(query=query, user_id=user_id, today=today, about_user=about_user)
        return "Goa"

    monkeypatch.setattr(search_tool, "answer_from_general_knowledge", answer)
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
    state = {"timezone": "Asia/Kolkata", "messages": [
        HumanMessage("bachelor trip in Dec"), AIMessage("Where from?"), ToolMessage("an email body", tool_call_id="t"),
        HumanMessage("[Pending-action classifier: CONFIRM] from Hyderabad, 6 of us"),
    ]}
    config = {"configurable": {"user_id": user_id}}
    assert await search_tool.search_the_web.coroutine(query="beach destinations", config=config, state=state) == "Goa"
    assert seen["query"] == "beach destinations" and seen["user_id"] == user_id and seen["today"]
    assert seen["about_user"] == (
        "time zone Asia/Kolkata; their recent messages, oldest first: bachelor trip in Dec | from Hyderabad, 6 of us"
    )                                                  # Wi's notes, Wi's replies and tool results never go


def test_web_search_with_nothing_known_sends_nothing_extra():
    assert search_tool.about_user({"messages": []}) == ""


# --- confirmation classifier ------------------------------------------------------------------------

@pytest.fixture
def fast_llm(monkeypatch):
    state = SimpleNamespace(reply="CONFIRM", calls=[], built=[], nudges=False)

    class Client:
        def complete(self, system, user, max_tokens, response_format, temperature):
            state.calls.append((system, user, max_tokens, temperature))
            if isinstance(state.reply, Exception):
                raise state.reply
            return state.reply

    def build(provider, model, api_key, *, usage):
        state.built.append((provider, model, api_key))
        return Client()

    agent = SimpleNamespace(provider="anthropic", model="big", fast_model="small",
                            anthropic_api_key="ak", openai_api_key="ok")
    monkeypatch.setattr(classifier, "get_settings", lambda: SimpleNamespace(agent=agent))
    monkeypatch.setattr(classifier, "build_client", build)
    monkeypatch.setattr(classifier, "get_data_access_settings", lambda: SimpleNamespace(
        feature_flags=SimpleNamespace(nudges_plumbing_enabled=state.nudges)))
    state.agent = agent
    return state


@pytest.mark.parametrize(("reply", "label"), [
    (" confirm\n", "CONFIRM"), ("CANCEL", "CANCEL"), ("modify", "MODIFY"), ("Sure!", "UNRELATED"),
    (RuntimeError("rate limited"), "UNRELATED"),
])
async def test_the_classifier_returns_a_known_label_or_unrelated(fast_llm, reply, label):
    fast_llm.reply = reply
    assert await classifier.classify_pending_reply("book it", "a calendar event 'x'", user_id=TEST_USER) == label


async def test_the_classifier_uses_the_fast_model_and_mentions_reminders_only_when_on(fast_llm):
    await classifier.classify_pending_reply("yes", "an email", user_id=TEST_USER)
    fast_llm.nudges = True
    fast_llm.agent.provider, fast_llm.agent.fast_model = "openai", ""
    await classifier.classify_pending_reply("yes", "a reminder question", user_id=TEST_USER)
    assert fast_llm.built == [("anthropic", "small", "ak"), ("openai", "big", "ok")]
    (first, user, max_tokens, temperature), (second, *_rest) = fast_llm.calls
    assert "reminder" not in first and "reminder" in second
    assert user == "Pending: an email\nUser's message: 'yes'" and (max_tokens, temperature) == (10, 0.0)


# --- carousel cards ------------------------------------------------------------------------------------

def _finalist(name, reason="", relationship=None, pid="p1"):
    return {"person": SimpleNamespace(id=pid, name=name, relationship=relationship), "reason": reason}


def test_circle_cards_carry_name_reason_avatar_and_a_prefilled_message_link():
    built = cards.build_circle_cards([
        _finalist("Asha Rao", "Did an H1B."),
        _finalist("Ravi", relationship={"type": "old_colleague"}, pid="p2"),
        _finalist("No Reason", relationship=None, pid="p3"),
        _finalist("Fourth", pid="p4"),
    ], "visa help?")
    assert len(built) == 3
    assert built[0]["body_text"] == "*Asha Rao*\nDid an H1B."
    assert built[1]["body_text"] == "*Ravi*\nold colleague"
    assert built[2]["body_text"] == "*No Reason*"
    assert built[0]["image_url"] == "https://i.pravatar.cc/512?u=p1"
    assert built[0]["button_url"].startswith("https://wa.me/16509067224?text=Hi%20Asha%20Rao%2C")


def test_circle_card_text_is_cut_to_metas_limit():
    body = cards.build_circle_cards([_finalist("A", "x" * 300)], "q")[0]["body_text"]
    assert len(body) == 160 and body.endswith("...")


def test_expert_cards_skip_unknown_experts_and_fit_the_reason():
    expert = EXPERTS[0]
    built = cards.build_expert_cards([
        {"expert_id": expert.id, "token": "tok1", "reason": "r" * 400},
        {"expert_id": "nobody", "token": "tok2"},
        {"expert_id": expert.id, "token": "tok3"},
    ], "https://wi.test/")
    assert len(built) == 2
    assert built[0]["button_url"] == "https://wi.test/expert/tok1"
    assert len(built[0]["body_text"]) <= 160 and built[0]["body_text"].endswith("...")
    assert built[1]["body_text"].startswith(f"*{expert.name}*") and "\n\n" not in built[1]["body_text"]


def test_expert_card_text_drops_a_reason_with_no_room():
    expert = SimpleNamespace(name="N" * 140, title="T", rating=4.9, price_usd=50, price_unit="call")
    assert "\n\n" not in cards._expert_card_text(expert, "a reason")
    assert len(cards._expert_card_text(expert, "a reason")) <= 160


# --- Meta send wrappers ----------------------------------------------------------------------------------

def test_meta_wrappers_forward_to_the_shared_client(monkeypatch):
    calls = []

    class Client:
        def __getattr__(self, name):
            def record(*args):
                calls.append((name, args))
                return "wamid.x"
            return record

    monkeypatch.setattr(meta_tool, "_client", Client())
    assert meta_tool.send_text_message("1", "hi") == "wamid.x"
    meta_tool.mark_read_with_typing_indicator("wamid.in")
    meta_tool.send_carousel_message("1", "b", [])
    meta_tool.send_carousel_template("1", "tpl", "en", [])
    meta_tool.send_cta_url_card("1", "img", "b", "Go", "https://x")
    meta_tool.send_reply_carousel_message("1", "b", [])
    assert [name for name, _ in calls] == [
        "send_text_message", "mark_read_with_typing_indicator", "send_carousel_message",
        "send_carousel_template", "send_cta_url_card", "send_reply_carousel_message"]


def test_reply_buttons_return_the_wamid_or_none(monkeypatch):
    client = SimpleNamespace(send_reply_buttons=lambda to, body, buttons: Sent("wamid.b"))
    monkeypatch.setattr(meta_tool, "_client", client)
    assert meta_tool.send_reply_buttons_message("1", "b", []) == "wamid.b"
    client.send_reply_buttons = lambda to, body, buttons: Rejected(400, "100", "bad", False)
    assert meta_tool.send_reply_buttons_message("1", "b", []) is None


# --- chat model factory -------------------------------------------------------------------------------------

@pytest.mark.parametrize(("provider", "cls_name"), [("anthropic", "ChatAnthropic"), ("openai", "ChatOpenAI")])
def test_the_chat_model_follows_the_provider_with_the_budget_callback(monkeypatch, provider, cls_name):
    built = []

    def fake(**kwargs):
        built.append(kwargs)
        return kwargs

    monkeypatch.setattr(agent_llm, cls_name, fake)
    monkeypatch.setattr(agent_llm, "get_settings", lambda: SimpleNamespace(agent=SimpleNamespace(
        provider=provider, model="m", anthropic_api_key="ak", openai_api_key="ok")))
    agent_llm.build_chat_model()
    kwargs, = built
    assert kwargs["model"] == "m" and isinstance(kwargs["callbacks"][0], agent_llm.BudgetCallback)
    if provider == "openai":
        # Zero data retention: never stored server-side, never the Responses API.
        assert kwargs["store"] is False and kwargs["use_responses_api"] is False and kwargs["api_key"] == "ok"
    else:
        assert kwargs["api_key"] == "ak"


# --- graph admin + server ---------------------------------------------------------------------------------------

async def test_the_graph_admin_route_deletes_that_users_graph(monkeypatch):
    deleted = []

    class Graph:
        async def delete_user(self, user_id):
            deleted.append(user_id)

    monkeypatch.setattr(graph_admin_api, "get_graph_service", lambda: Graph())
    assert await graph_admin_api.delete_user_graph(str(USER)) == {"status": "deleted"}
    assert deleted == [USER]


async def test_health_reports_the_service_and_commit():
    body = await server.health_check()
    assert body["status"] == "healthy" and body["service"] == "wi-super-root" and "commit" in body


async def test_an_unhandled_exception_is_a_generic_500():
    request = SimpleNamespace(url=SimpleNamespace(path="/x"), method="GET")
    response = await server.log_unhandled_exception(request, RuntimeError("secret detail"))
    assert response.status_code == 500 and b"secret detail" not in response.body


async def test_the_lifespan_starts_and_stops_every_background_task(monkeypatch):
    events = []

    async def ensure(name):
        events.append(("schema", name))

    async def connect_graph(ready, stop):
        ready.set()
        await stop.wait()
        events.append("graph connect stopped")

    def consumer(name):
        async def run(stop):
            events.append(f"{name} started")
            await stop.wait()
            events.append(f"{name} stopped")
        return run

    async def init():
        events.append("checkpointer up")

    async def close():
        events.append("checkpointer down")

    class Graph:
        async def close(self):
            raise RuntimeError("already closed")   # logged, never fatal

    async def db_close():
        events.append("db closed")

    monkeypatch.setattr(server, "ensure_code_matches_database", ensure)
    monkeypatch.setattr(server, "_connect_graph", connect_graph)
    monkeypatch.setattr(server, "init_checkpointer", init)
    monkeypatch.setattr(server, "close_checkpointer", close)
    monkeypatch.setattr(server.personfinder_ingestion_consumer, "run", consumer("personfinder"))
    monkeypatch.setattr(server.rag_ingestion_consumer, "run", consumer("rag"))
    monkeypatch.setattr(server.rag_retention, "run", consumer("retention"))
    monkeypatch.setattr(server, "get_graph_service", lambda: Graph())
    monkeypatch.setattr(server.db_manager, "close", db_close)

    async with server.lifespan(server.app):
        for _ in range(5):
            await asyncio.sleep(0)
        assert {"personfinder started", "rag started", "retention started"} <= set(events)
    assert events[0] == ("schema", "wi-super-root")
    assert events[-3:] == ["graph connect stopped", "checkpointer down", "db closed"]
    assert {"personfinder stopped", "rag stopped", "retention stopped"} <= set(events)
