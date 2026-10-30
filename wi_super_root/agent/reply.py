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
    buttons: List[ReplyButton] = field(default_factory=list)


@dataclass
class AgentReply:
    messages: List[OutboundMessage]

    @classmethod
    def from_text(cls, text: str) -> "AgentReply":
        return cls([OutboundMessage(text)])

    @property
    def text(self) -> str:
        """All message text joined - for logging and evals, not delivery."""
        return "\n\n".join(m.text for m in self.messages)
