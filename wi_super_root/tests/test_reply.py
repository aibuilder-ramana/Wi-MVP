"""graph.reply_from_result (what gets sent) and pipeline.send_agent_reply
(how it goes out)."""
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent.graph import reply_from_result
from wi_super_root.agent.tools.reminders.reminders_tool import REMINDER_ARTIFACT_KIND
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage
from wi_super_root.whatsapp.turns import send_agent_reply


def _nudge_tool_message(text, buttons=None, call_id="1"):
    artifact = {"kind": REMINDER_ARTIFACT_KIND, "status": "completed", "text": text, "buttons": buttons or []}
    return ToolMessage(content=text, tool_call_id=call_id, artifact=artifact)


def test_a_plain_answer_is_the_models_final_message():
    reply = reply_from_result({"messages": [HumanMessage("hi"), AIMessage("hello there")]})
    assert reply.messages == [OutboundMessage("hello there")]


def test_provider_content_blocks_are_flattened():
    reply = reply_from_result({"messages": [HumanMessage("hi"), AIMessage([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}])]})
    assert reply.text == "ab"


def test_a_nudge_artifact_is_sent_verbatim_with_its_buttons():
    buttons = [{"id": "nudge:done:1", "title": "Done"}]
    messages = [
        HumanMessage("remind me"),
        AIMessage("", tool_calls=[{"name": "manage_reminders", "args": {}, "id": "1"}]),
        _nudge_tool_message("Set - I'll remind you to call Mom tomorrow.", buttons),
    ]
    reply = reply_from_result({"messages": messages})
    assert reply.messages == [OutboundMessage("Set - I'll remind you to call Mom tomorrow.", buttons)]


def test_the_model_cannot_reword_a_confirmed_time():
    messages = [
        HumanMessage("remind me"),
        AIMessage("", tool_calls=[{"name": "manage_reminders", "args": {}, "id": "1"}]),
        _nudge_tool_message("Set - tomorrow (Fri Oct 30) at 3:00 PM PDT."),
        AIMessage("Done! I set it for 4pm."),                      # a model rewrite that must be ignored
    ]
    assert reply_from_result({"messages": messages}).text == "Set - tomorrow (Fri Oct 30) at 3:00 PM PDT."


def test_two_reminders_in_one_message_are_two_replies_in_order():
    messages = [
        HumanMessage("remind me X and Y"),
        AIMessage("", tool_calls=[{"name": "manage_reminders", "args": {}, "id": "1"}, {"name": "manage_reminders", "args": {}, "id": "2"}]),
        _nudge_tool_message("first", call_id="1"),
        _nudge_tool_message("second", call_id="2"),
    ]
    assert [m.text for m in reply_from_result({"messages": messages}).messages] == ["first", "second"]


def test_artifacts_from_earlier_turns_in_the_thread_are_ignored():
    messages = [
        HumanMessage("remind me earlier"),
        AIMessage("", tool_calls=[{"name": "manage_reminders", "args": {}, "id": "1"}]),
        _nudge_tool_message("OLD reply"),
        HumanMessage("what's the weather"),
        AIMessage("sunny"),
    ]
    assert reply_from_result({"messages": messages}).text == "sunny"


def test_other_tools_artifacts_are_not_mistaken_for_nudge_replies():
    other = ToolMessage(content="x", tool_call_id="1", artifact={"kind": "something_else", "text": "nope"})
    reply = reply_from_result({"messages": [HumanMessage("q"), other, AIMessage("final answer")]})
    assert reply.text == "final answer"


# --------------------------------------------------------------- sending

class Recorder:
    def __init__(self, buttons_ok=True):
        self.texts, self.buttons, self.buttons_ok = [], [], buttons_ok

    def send_text(self, to, body):
        self.texts.append(body)
        return f"wamid.t{len(self.texts)}"

    def send_buttons(self, to, body, buttons):
        self.buttons.append((body, buttons))
        return f"wamid.b{len(self.buttons)}" if self.buttons_ok else None


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import wi_super_root.whatsapp.turns as pipeline

    async def instant(_):
        return None

    monkeypatch.setattr(pipeline.asyncio, "sleep", instant)


async def test_a_buttons_message_goes_out_whole_never_chunked():
    rec = Recorder()
    long_text = "\n\n".join(f"paragraph {i}" for i in range(8))
    await send_agent_reply(rec.send_text, rec.send_buttons, "1555",
                           AgentReply([OutboundMessage(long_text, [{"id": "a", "title": "Done"}])]))
    assert rec.texts == [] and rec.buttons == [(long_text, [{"id": "a", "title": "Done"}])]


async def test_plain_text_that_fits_goes_as_one_message():
    rec = Recorder()
    await send_agent_reply(rec.send_text, rec.send_buttons, "1555", AgentReply.from_text("one\n\ntwo\n\nthree"))
    assert rec.texts == ["one\n\ntwo\n\nthree"] and rec.buttons == []


async def test_a_buttons_message_over_whatsapps_limit_puts_the_buttons_on_the_last_section():
    rec = Recorder()
    text = "\n\n".join(["x" * 600, "y" * 600, "Set it?"])
    await send_agent_reply(rec.send_text, rec.send_buttons, "1555",
                           AgentReply([OutboundMessage(text, [{"id": "y", "title": "Yes"}])]))
    assert rec.texts == ["x" * 600]                                  # what doesn't fit goes first, as text
    assert rec.buttons == [("y" * 600 + "\n\nSet it?", [{"id": "y", "title": "Yes"}])]   # within 1,024


async def test_if_the_buttons_send_fails_the_text_is_still_delivered():
    rec = Recorder(buttons_ok=False)
    await send_agent_reply(rec.send_text, rec.send_buttons, "1555",
                           AgentReply([OutboundMessage("Reminder set.", [{"id": "a", "title": "Done"}])]))
    assert rec.texts == ["Reminder set."]


async def test_multiple_messages_are_sent_in_order():
    rec = Recorder()
    await send_agent_reply(rec.send_text, rec.send_buttons, "1555",
                           AgentReply([OutboundMessage("first"), OutboundMessage("second", [{"id": "a", "title": "Done"}]),
                                       OutboundMessage("third")]))
    assert rec.texts == ["first", "third"] and [b[0] for b in rec.buttons] == ["second"]


async def test_without_a_buttons_sender_text_still_goes_out():
    rec = Recorder()
    await send_agent_reply(rec.send_text, None, "1555", AgentReply([OutboundMessage("hi", [{"id": "a", "title": "Done"}])]))
    assert rec.texts == ["hi"]


def test_a_note_goes_under_the_last_message():
    reply = AgentReply([OutboundMessage("one"), OutboundMessage("two")]).with_note("note")
    assert [m.text for m in reply.messages] == ["one", "two\n\nnote"]


@pytest.mark.parametrize("last", [OutboundMessage("Set it?", [{"id": "y", "title": "Yes"}]), OutboundMessage("x" * 4095)])
def test_a_note_goes_on_its_own_after_buttons_or_a_full_message(last):
    reply = AgentReply([last]).with_note("note")
    assert reply.messages == [last, OutboundMessage("note")]


def test_a_note_never_turns_nothing_into_a_message():
    assert AgentReply([]).with_note("note").messages == []
