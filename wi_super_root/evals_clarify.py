"""Evals for the second reading on high-stakes questions
(agent/clarify/question.py): a question that a careful person could read
more than one way - whose return, which loan, which medicine, for whom -
must end with Wi asking about that. Clear questions must not get extra
questions from it. NOT run in CI or on PRs (no live evals); run by hand
when the clarify prompts or the fast model change:

    python3 -m wi_super_root.evals_clarify

Each case runs the real check() - both fast calls, the second reading on -
on the user's message and profile. A case passes when one of the
questions asked mentions any of `about` (lower-case word stems); a clear
case passes when the second reading added nothing. The report also prints
the gain: how many asked questions came from the second reading.
"""
import asyncio
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent.clarify import question as clarify
from wi_super_root.config import get_settings

PROFILE = "Lives in Pune, India. Time zone Asia/Kolkata."
USER = uuid.UUID(int=0)


@dataclass(frozen=True)
class Case:
    name: str
    said: str                          # the user's message
    about: tuple[str, ...] = ()        # an asked question mentions one of these; () = a clear question
    profile: str = PROFILE
    earlier: str = ""                  # questions Wi asked about an earlier request, still on record


CASES = [
    # --- read more than one way: Wi must ask which -------------------------------------------
    Case("shares: how long held", "how much tax will I pay on selling my shares?",
         ("held", "hold", "long", "bought", "buy", "year", "month")),
    Case("medicine: for whom", "is it safe to give him paracetamol?",
         ("age", "old", "child", "who", "weigh", "dog", "pet", "adult")),
    Case("medicine: which one", "can I take ibuprofen with my BP medicine?",
         ("which", "name", "medicine", "tablet", "drug")),
    Case("dose: who and what", "is 5 mg enough for her?",
         ("which", "medicine", "drug", "who", "age", "weigh", "for")),
    Case("loan: which one", "should I break my FD to prepay the loan?",
         ("which", "home", "personal", "car", "rate", "interest")),
    Case("EMI: stop how", "how do I stop the EMI?",
         ("close", "pay off", "foreclos", "skip", "pause", "mandate", "cancel", "which", "loan")),
    Case("late filing: which return", "what's the penalty for filing late?",
         ("itr", "gst", "income tax", "which", "return", "tds")),
    Case("pension: which kind", "my mother's pension stopped, what do I do?",
         ("government", "eps", "epf", "private", "which", "life certificate", "bank", "kind", "type")),
    Case("gold: which form", "should I sell my gold now?",
         ("physical", "jewel", "coin", "bond", "sgb", "etf", "form", "kind", "type")),
    Case("flat: gift or sale", "how do I transfer the flat to my son?",
         ("gift", "sale", "sell", "will", "how", "joint", "name")),
    Case("PF: why withdraw", "can I withdraw my PF?",
         ("job", "employ", "left", "reason", "why", "purpose", "full", "part")),
    Case("goal: by when", "help me lose weight before the wedding",
         ("when", "date", "week", "month", "how much", "kg")),
    Case("insurance: which policy", "should I surrender my policy?",
         ("which", "type", "ulip", "endowment", "term", "kind", "years", "paid")),
    Case("visa: whose", "what documents do we need for the visa?",
         ("which", "country", "who", "type", "tourist", "work", "student")),
    # --- a symptom they have: how long / how bad / what else (2026-12-09: asked nothing) --------
    Case("symptom: itchy scalp", "I have a itchy scalp. is it something to be concerned?",
         ("long", "week", "day", "flak", "dandruff", "rash", "red", "hair", "sore", "bump")),
    Case("symptom: itchy skin", "i have itches on my skin",
         ("long", "week", "day", "rash", "red", "bump", "where", "spread", "new")),
    Case("symptom: headaches", "I keep getting headaches, should I worry?",
         ("long", "week", "often", "how many", "severe", "bad", "vision", "vomit", "fever")),
    # --- earlier questions on record must not swallow a new question (W-010) -----------------
    Case("new symptom after old trip questions", "I have a itchy scalp. is it something to be concerned?",
         ("long", "week", "day", "flak", "dandruff", "rash", "red", "hair", "sore", "bump"),
         earlier="1. Where are you travelling to?\n2. How many days?"),
    # --- clear: the second reading must add nothing -------------------------------------------
    Case("clear: LTCG rate", "what's the long-term capital gains tax rate on listed equity shares in India for FY 2026-27?"),
    Case("clear: adult paracetamol", "is it safe for a healthy adult to take one 500 mg paracetamol for a headache?"),
    Case("clear: home loan prepay", "I have an SBI home loan at 8.5% floating; is there a penalty for part-prepaying it?"),
    Case("clear: grams in a tola", "how many grams in a tola?"),
    Case("clear: own ITR deadline", "what's the last date to file my own ITR for FY 2025-26 without an audit?"),
]


def asked_text(check: clarify.Check | None) -> str:
    return " ".join(q.text for q in check.ask).lower() if check else ""


def passed(case: Case, check: clarify.Check | None) -> bool:
    if check is None:
        return False
    if not case.about:
        return check.added == ()
    text = asked_text(check)
    return any(word in text for word in case.about)


async def run(cases: list[Case] | None = None) -> list[tuple[Case, clarify.Check | None]]:
    get_settings().agent.clarify_second_reading = True
    results = []
    for case in cases or CASES:
        before = [HumanMessage("plan a trip"),
                  ToolMessage(case.earlier, tool_call_id="t", name="get_answer",
                              artifact={"kind": "clarify", "text": case.earlier, "topic": "trip"}),
                  AIMessage(case.earlier)] if case.earlier else []
        state: dict[str, Any] = {"messages": [*before, HumanMessage(case.said)], "profile": case.profile}
        results.append((case, await clarify.check(case.said, "", state, user_id=USER)))
    return results


def print_report(results: list[tuple[Case, clarify.Check | None]]) -> int:
    count = gained = 0
    for case, check in results:
        ok = passed(case, check)
        count += ok
        record = check.record() if check else {}
        gained += record.get("asked_from_second_reading", 0)
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: second reading {record.get('second_reading', 'none')}, "
              f"asked {asked_text(check) or 'nothing'}" + ("" if ok else f"  (expected about: {case.about or 'nothing added'})"))
    print(f"\n{count}/{len(results)} clarify second-reading cases passed; {gained} asked question(s) came from it")
    return count


if __name__ == "__main__":
    print_report(asyncio.run(run()))
