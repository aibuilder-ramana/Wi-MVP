"""Evals for the web chat's topic check (agent/reply/topic.py): does a message
continue the open conversation, or start a new one? NOT run in CI or on PRs
(no live evals); run by hand when its prompt or the fast model changes:

    python3 -m wi_super_root.evals_topic

Leaving a conversation by mistake loses its context, so every "same" case
must stay; a "new" case passes when it moves (a missed move is the milder
failure, but still counted).
"""
import asyncio
import uuid
from dataclasses import dataclass

from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.reply import topic

USER = uuid.UUID(int=0)

MAJOR = ("What should my child major in?", [
    Exchange("user", "What should my child major in?"),
    Exchange("wi", "To get this right for you, a few quick questions:\n1. What are your child's main interests?\n"
                   "2. What subjects does your child excel in?\n3. How important are job prospects?"),
])
BACK = ("My lower back hurts after sitting", [
    Exchange("user", "My lower back hurts after sitting all day"),
    Exchange("wi", "Try a 5-minute stretch every hour, raise your screen to eye level, and see a physio if it lasts "
                   "more than two weeks."),
])
EMAIL = ("Email to my landlord", [
    Exchange("user", "draft an email to my landlord about the leaking tap"),
    Exchange("wi", "Here's a draft: 'Hi Ramesh, the kitchen tap has been leaking since Monday...' Send it?"),
])


@dataclass(frozen=True)
class Case:
    name: str
    chat: tuple[str, list[Exchange]]
    said: str
    new: bool


CASES = [
    # --- stays: answers, follow-ups, short replies ----------------------------------------------
    Case("live: answers to Wi's questions", MAJOR, "1. arts\n2. animals and wildlife\n3. somewhat important", False),
    Case("answers in one line", MAJOR, "she loves drawing and animals, good at biology, jobs matter a bit", False),
    Case("follow-up: what about", MAJOR, "what about economics?", False),
    Case("follow-up: college", MAJOR, "which colleges in India are good for that?", False),
    Case("thanks", BACK, "thanks, that helps", False),
    Case("follow-up: same body", BACK, "and what if my neck hurts too?", False),
    Case("follow-up: doctor", BACK, "can you find a physio near me?", False),
    Case("yes to the draft", EMAIL, "yes send it", False),
    Case("change the draft", EMAIL, "make it more polite and mention it's urgent", False),
    Case("one word", BACK, "ok", False),
    # --- moves: a different problem -------------------------------------------------------------
    Case("trip after major", MAJOR, "plan a 4 day trip to goa in march for two", True),
    Case("money after back", BACK, "should I prepay my home loan or invest in mutual funds?", True),
    Case("reminder after major", MAJOR, "remind me to pay the electricity bill on friday", True),
    Case("health after email", EMAIL, "my son has had a fever for three days, what should I do?", True),
    Case("visa after back", BACK, "how do I apply for a US tourist visa from Bangalore?", True),
]


async def run(cases: list[Case] | None = None) -> list[tuple[Case, topic.Topic]]:
    return [(c, await topic.decide(c.said, c.chat[0], c.chat[1], user_id=USER)) for c in cases or CASES]


def print_report(results: list[tuple[Case, topic.Topic]]) -> int:
    count = 0
    for case, got in results:
        ok = got.new == case.new
        count += ok
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: {'new' if got.new else 'same'}"
              + (f" ({got.title})" if got.title else "") + ("" if ok else f"  (expected {'new' if case.new else 'same'})"))
    print(f"\n{count}/{len(results)} topic cases passed")
    return count


if __name__ == "__main__":
    print_report(asyncio.run(run()))
