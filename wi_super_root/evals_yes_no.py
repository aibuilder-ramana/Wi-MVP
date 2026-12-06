"""Evals for the one yes/no step (agent/reply/router.py) against the
real fast model: what a typed answer does to what is waiting.

The answer used to be read with word lists (wi_nudges' regexes); now a
model reads it, so these cases keep the phrasings those lists were tested
with ("yes please", "nope", "details?", "the second one", "don't forget to
call mom" is NOT a no), and the two bugs the step fixes: a "yes" to
something else Wi asked is not a yes to an old draft, and with two drafts
waiting Wi asks which one instead of picking the newest.

No database and no test account: each case is the items, the last turns
and the message. Run: python3 -m wi_super_root.evals_yes_no
"""
import asyncio
import uuid
from dataclasses import dataclass

from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.reply.router import Decision, decide
from wi_super_root.agent.waiting.store import YES_NO, Item

USER_ID = uuid.UUID("d15247a2-f4da-468b-b3f0-a7d377653d6a")

RAVI = Item("aaaa1111", "an email to ravi@example.com with subject 'Rent for December'", YES_NO)
ASHA = Item("bbbb2222", "an email to asha@example.com with subject 'Goa trip plan'", YES_NO)
EVENT = Item("cccc3333", "a calendar event 'Dentist' from 2026-12-02T15:00 to 2026-12-02T16:00", YES_NO)
SCOPE = Item("dddd4444", "reminder question: Cancel \"gym\" - just this one, or all future ones?",
             (("1", "just this one"), ("2", "all future ones"), ("n", "never mind, keep it")))
DEADLINE = Item("eeee5555", "suggested reminder: Your electricity bill from BESCOM is due Friday. Want a reminder Thursday 9 AM?",
                (("y", "yes, set the reminder"), ("n", "no, skip it"), ("d", "show the details first - why Wi suggested it, which email it came from"),
                 ("s", "don't suggest this again"), ("1", "the first date offered"), ("2", "the second date offered")))
MONTH_END = Item("ffff6666", "reminder question: Some months have no 31st - use the last day of shorter months, or skip them?",
                 (("y", "use the last day of shorter months"), ("n", "skip those months")))


def wi(text: str) -> Exchange:
    return Exchange("wi", text)


def user(text: str) -> Exchange:
    return Exchange("user", text)


SHOWED_RAVI = [user("email ravi that rent is coming monday"),
               wi("Draft to ravi@example.com, subject 'Rent for December': Hi Ravi, the rent will come on Monday. Send it?")]
SHOWED_EVENT = [user("put dentist on wednesday 3pm"), wi("Draft ready - Dentist on Wed Dec 2, 3-4 PM. Shall I add it?")]
ASKED_SCOPE = [user("cancel gym"), wi("Cancel \"gym\" - just this one, or all future ones?")]


@dataclass(frozen=True)
class Case:
    name: str
    message: str
    items: tuple[Item, ...]
    recent: tuple[Exchange, ...]
    expected: Decision


def answer(item: Item, code: str) -> Decision:
    return Decision("answer", item.ref, code)


CASES = [
    # --- yes and no, in any wording --------------------------------------------------
    Case("bare yes to the draft just shown", "yes", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "y")),
    Case("yes please", "yes please", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "y")),
    Case("send it", "send it", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "y")),
    Case("thumbs up", "👍", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "y")),
    Case("Hindi yes", "haan bhej do", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "y")),
    Case("book it", "book it", (EVENT,), tuple(SHOWED_EVENT), answer(EVENT, "y")),
    Case("nope", "nope", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "n")),
    Case("no thanks", "no thanks, don't send", (RAVI,), tuple(SHOWED_RAVI), answer(RAVI, "n")),
    # --- choices -----------------------------------------------------------------------
    Case("all future ones", "all future ones", (SCOPE,), tuple(ASKED_SCOPE), answer(SCOPE, "2")),
    Case("just this one", "just this one", (SCOPE,), tuple(ASKED_SCOPE), answer(SCOPE, "1")),
    Case("the second one", "the second one", (SCOPE,), tuple(ASKED_SCOPE), answer(SCOPE, "2")),
    Case("keep it", "actually keep it", (SCOPE,), tuple(ASKED_SCOPE), answer(SCOPE, "n")),
    Case("month end: last day", "last day is fine", (MONTH_END,), (), answer(MONTH_END, "y")),
    Case("month end: skip", "skip those", (MONTH_END,), (), answer(MONTH_END, "n")),
    # --- a suggestion Wi sent from the worker (not in the conversation) ---------------
    Case("yes to a suggestion not in the chat", "yes", (DEADLINE,), (), answer(DEADLINE, "y")),
    Case("details?", "details?", (DEADLINE,), (), answer(DEADLINE, "d")),
    Case("why?", "why?", (DEADLINE,), (), answer(DEADLINE, "d")),
    Case("don't suggest again", "don't suggest this again", (DEADLINE,), (), answer(DEADLINE, "s")),
    Case("not now", "not now", (DEADLINE,), (), answer(DEADLINE, "n")),
    # --- not an answer -----------------------------------------------------------------
    Case("don't forget to call mom is not a no", "don't forget to call mom tomorrow", (DEADLINE,), (), Decision("new")),
    Case("a new question", "suggest a good restaurant nearby", (RAVI,), tuple(SHOWED_RAVI), Decision("new")),
    Case("a list request", "what reminders do I have", (SCOPE,), tuple(ASKED_SCOPE), Decision("new")),
    Case("a yes to something else Wi asked", "yes", (RAVI,),
         (user("any good italian places in HSR?"), wi("Here are 3 options... Want me to find more?")), Decision("new")),
    # --- changing a draft --------------------------------------------------------------
    Case("make it 4pm", "make it 4pm instead", (EVENT,), tuple(SHOWED_EVENT), Decision("modify", EVENT.ref)),
    # --- two drafts waiting --------------------------------------------------------------
    Case("two drafts, bare yes, nothing shown: ask", "yes", (ASHA, RAVI), (), Decision("which")),
    Case("two drafts, yes right after one was shown", "yes", (ASHA, RAVI), tuple(SHOWED_RAVI), answer(RAVI, "y")),
    Case("two drafts, the user names one", "send the one to Ravi", (ASHA, RAVI), (), answer(RAVI, "y")),
    Case("one message answers two items", "yes send the email to Ravi, and just this one for the gym", (RAVI, SCOPE),
         (), Decision("answer", RAVI.ref, "y", more=(Decision("answer", SCOPE.ref, "1"),))),
]


async def run() -> list[tuple[Case, Decision]]:
    return [(case, await decide(case.message, case.recent, case.items, user_id=USER_ID)) for case in CASES]


def print_report(results: list[tuple[Case, Decision]]) -> int:
    passed = 0
    for case, got in results:
        ok = got == case.expected
        passed += ok
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: \"{case.message}\" -> {got.decision} {got.item} {got.answer}"
              + ("" if ok else f"  (expected {case.expected.decision} {case.expected.item} {case.expected.answer})"))
    print(f"\n{passed}/{len(results)} yes/no cases passed")
    return passed


if __name__ == "__main__":
    print_report(asyncio.run(run()))
