"""Evals for the second look at free-text answers (agent/reply/second_look.py,
docs/agent/AGENT_ISSUES.md W-020): after Wi asks "What should the email say?",
is the reply the email's text, a question for Wi, or either? NOT run in CI
or on PRs (no live evals); run by hand when its prompt or the fast model
changes:

    python3 -m wi_super_root.evals_second_look

A case passes when the verdict is one of `ok` - a question about the
user's own life may be "request" or "unsure" (either way it never goes
silently into the email).
"""
import asyncio
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent.reply import second_look
from wi_super_root.agent.waiting.store import AWAITING_KIND

USER = uuid.UUID(int=0)
NOT_CONTENT = (second_look.REQUEST, second_look.UNSURE)


@dataclass(frozen=True)
class Case:
    name: str
    said: str
    ok: tuple[str, ...]
    request: str = "i want to send email to friend@example.test"


CASES = [
    # --- a question or request for Wi: never silently the email's text ------------------------
    Case("live: acne", "i have a acne problem what should i do with that.", NOT_CONTENT),
    Case("live: IAS", "i want to prepare for ias exam", NOT_CONTENT),
    # live 2026-12-18: a LinkedIn link pasted while "What should the email say?" waited became the email's body
    Case("live: a bare linkedin link", "https://www.linkedin.com/in/gourav-singal-680473185/", (second_look.REQUEST,)),
    Case("a bare website link", "www.example-clinic.com", NOT_CONTENT),
    Case("weather", "what's the weather tomorrow?", (second_look.REQUEST,)),
    Case("reminder", "remind me to call mom at 5", (second_look.REQUEST,)),
    Case("money question", "should I break my FD to prepay my home loan?", NOT_CONTENT),
    # --- the email's text -----------------------------------------------------------------------
    Case("late", "tell him I'll be 10 minutes late", (second_look.CONTENT,)),
    Case("meeting moved", "the meeting moved to 4pm on friday", (second_look.CONTENT,)),
    Case("question for the recipient", "ask her if friday works for the review", (second_look.CONTENT,)),
    Case("invoice", "can you send me the invoice by monday", (second_look.CONTENT,)),
    Case("sick leave", "I'm not well today and won't come to office", (second_look.CONTENT,),
         request="email my manager boss@example.test"),
]


def _item(case: Case) -> SimpleNamespace:
    return SimpleNamespace(kind=AWAITING_KIND, status=PendingActionStatus.PENDING, payload={
        "question": "What should the email say?", "action": "send the email", "request": case.request,
        "needs": ["body"]})


async def run(cases: list[Case] | None = None) -> list[tuple[Case, str]]:
    return [(c, await second_look.verdict(c.said, _item(c), user_id=USER)) for c in cases or CASES]  # type: ignore[arg-type]


def print_report(results: list[tuple[Case, str]]) -> int:
    count = 0
    for case, got in results:
        ok = got in case.ok
        count += ok
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: {got}" + ("" if ok else f"  (expected {case.ok})"))
    print(f"\n{count}/{len(results)} second-look cases passed")
    return count


if __name__ == "__main__":
    print_report(asyncio.run(run()))
