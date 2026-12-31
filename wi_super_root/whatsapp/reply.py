"""What the agent hands back to the channel: one or more outbound
messages, each plain text or text with reply buttons. Replaces the bare
string ainvoke_agent used to return, so a tool (manage_reminders) can control
the exact text AND the buttons - a message with buttons is sent whole,
never split into chunks like long text is.
"""
from dataclasses import dataclass, field, replace
from typing import List

from wi_meta import ReplyButton

_MAX_TEXT_CHARS = 4096          # WhatsApp's limit for one text message


@dataclass
class OutboundMessage:
    text: str
    buttons: list[ReplyButton] = field(default_factory=list)


@dataclass
class AgentReply:
    messages: list[OutboundMessage]
    # get_answer decided "research" this turn (after clarification, by the
    # criticality score, a plan or a possible emergency): an expert may follow.
    researched: bool = False
    # The complete question get_answer answered (what they asked plus their
    # clarifying answers): what an expert is matched on and first told.
    question: str = ""
    billable: bool = True

    @classmethod
    def from_text(cls, text: str) -> "AgentReply":
        # Empty/falsy text means "send nothing" (a tool that already sent its
        # own message, e.g. a template) - an empty-but-present
        # OutboundMessage would still reach send_agent_reply and get sent
        # as a blank message.
        return cls([OutboundMessage(text)] if text else [])

    def with_note(self, note: str) -> "AgentReply":
        """A copy with `note` under the last message. The note goes on its own
        when that message has buttons (WhatsApp caps its text much lower) or
        has no room left. Nothing to send stays nothing to send."""
        if not self.messages:
            return self
        *earlier, last = self.messages
        joined = f"{last.text}\n\n{note}"
        if last.buttons or len(joined) > _MAX_TEXT_CHARS:
            return replace(self, messages=[*self.messages, OutboundMessage(note)])
        return replace(self, messages=[*earlier, OutboundMessage(joined)])

    @property
    def text(self) -> str:
        """All message text joined - for logging and evals, not delivery."""
        return "\n\n".join(m.text for m in self.messages)
