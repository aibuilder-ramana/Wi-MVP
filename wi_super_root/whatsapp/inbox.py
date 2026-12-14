"""Messages a person sends close together are answered as one turn
(docs/agent/AGENT_ISSUES.md W-008).

People split one thought over several WhatsApp messages ("send this
invite again for tomorrow 8:30" + "ist time."). Each arrives as its own
webhook call; answered one by one, every part gets its own reply, often
the same one twice (live, 9 Dec).

- A turn waits until the person has paused for `settle` seconds (at most
  `max_wait`), then takes every text message waiting from them: one turn,
  one reply. Messages that came in while an earlier turn ran are taken
  together by the next turn.
- A message that arrived while Wi was still answering the previous one
  `follows` it: the agent is told so (graph.follow_up_note), answers what
  it adds, and doesn't repeat the reply that just went out.
- Button taps are never merged - each answers its own item.
- A swipe-reply quotes one of Wi's messages (reply_to); merged messages
  keep the first quote.

All of it runs under the per-number turn lock (turns.py), so one task per
number reads and changes that number's waiting list at a time.
"""
import asyncio
import time
from dataclasses import dataclass, field

# A follow-up this long after the previous reply went out is a new message.
FOLLOW_UP_WITHIN = 60.0
# Last replies kept this long (seconds), then forgotten.
_REPLY_MEMORY = 600.0


@dataclass(eq=False)
class Inbound:
    body: str
    message_id: str | None
    arrived: float = field(default_factory=time.monotonic)
    tap: bool = False
    reply_to: str | None = None       # the WhatsApp id of Wi's message this swipe-replies to


@dataclass(frozen=True)
class Taken:
    """What one turn answers: the messages, their text as one, and the
    previous message this continues, if any."""
    items: tuple[Inbound, ...]
    follows: str | None = None

    @property
    def body(self) -> str:
        return "\n".join(item.body for item in self.items)

    @property
    def reply_to(self) -> str | None:
        return next((item.reply_to for item in self.items if item.reply_to), None)

    @property
    def message_ids(self) -> tuple[str, ...]:
        return tuple(item.message_id for item in self.items if item.message_id)


class Inbox:
    def __init__(self) -> None:
        self._waiting: dict[str, list[Inbound]] = {}
        self._last_reply: dict[str, tuple[float, str]] = {}

    def add(self, number: str, item: Inbound) -> None:
        self._waiting.setdefault(number, []).append(item)

    async def take(self, number: str, item: Inbound, settle: float, max_wait: float) -> Taken | None:
        """Called holding the number's turn lock. None when an earlier turn
        already answered `item` together with its own message."""
        waiting = self._waiting.get(number, [])
        if item not in waiting:
            return None
        if item.tap:
            taken: list[Inbound] = [item]
        else:
            await self._settle(waiting, settle, max_wait)
            taken = [i for i in waiting if not i.tap]
        for i in taken:
            waiting.remove(i)
        if not waiting:
            self._waiting.pop(number, None)
        return Taken(tuple(taken), self._follows(number, taken[0]))

    @staticmethod
    async def _settle(waiting: list[Inbound], settle: float, max_wait: float) -> None:
        """Until the person has paused for `settle` seconds, or max_wait."""
        if settle <= 0:
            return
        deadline = time.monotonic() + max_wait
        while True:
            texts = [i.arrived for i in waiting if not i.tap]
            now = time.monotonic()
            pause = (max(texts) + settle - now) if texts else 0
            if pause <= 0 or now >= deadline:
                return
            await asyncio.sleep(min(pause, deadline - now))

    def _follows(self, number: str, first: Inbound) -> str | None:
        last = self._last_reply.get(number)
        if last is None:
            return None
        sent_at, previous = last
        return previous if first.arrived < sent_at and sent_at - first.arrived <= FOLLOW_UP_WITHIN else None

    def replied(self, number: str, body: str) -> None:
        """The reply to `body` has just gone out."""
        now = time.monotonic()
        self._last_reply[number] = (now, body)
        for other in [n for n, (at, _) in self._last_reply.items() if now - at > _REPLY_MEMORY]:
            self._last_reply.pop(other, None)

