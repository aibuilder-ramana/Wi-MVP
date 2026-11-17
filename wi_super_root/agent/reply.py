"""What the agent hands back to the channel: one or more outbound
messages, each plain text or text with reply buttons. Replaces the bare
string ainvoke_agent used to return, so a tool (manage_nudges) can control
the exact text AND the buttons - a message with buttons is sent whole,
never split into chunks like long text is.
"""
from dataclasses import dataclass, field
from typing import List

from wi_meta import ReplyButton


@dataclass
class OutboundMessage:
    text: str
    buttons: list[ReplyButton] = field(default_factory=list)


@dataclass
class AgentReply:
    messages: list[OutboundMessage]

    @classmethod
    def from_text(cls, text: str) -> "AgentReply":
        # Empty/falsy text means "send nothing" (see
        # onboarding/__init__.py's handle_presignup, the only producer of
        # one) - an empty-but-present OutboundMessage would still reach
        # send_agent_reply and get sent as a blank message.
        return cls([OutboundMessage(text)] if text else [])

    @property
    def text(self) -> str:
        """All message text joined - for logging and evals, not delivery."""
        return "\n\n".join(m.text for m in self.messages)
