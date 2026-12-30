"""Hand-run cases for the expert's assistant in the 1-1 chat (owner,
2026-12-30): it clarifies first with questions and likely answers (the way Wi
asks), never asks again what the user answered (also "not sure"), and when it
has what it needs it answers with no questions, after which the user books a
call. Run by hand with the live model when the twin's prompt or model
changes. Never in CI (test_evals_expert_twin_structure.py only checks the
cases are well formed).

    python -m wi_expert.evals_expert_twin

Prints only case names and pass/fail; the conversations stay in this file.
"""
import asyncio
import sys
import uuid
from dataclasses import dataclass

from llm_gateway.clients import acomplete
from wi_expert.expert_chats import twin
from wi_expert.expert_chats.twin import ExpertiseFact, HistoryItem, TwinContext


@dataclass(frozen=True)
class Case:
    name: str
    # (sender, body) pairs; the last user messages are the new ones.
    conversation: tuple[tuple[str, str], ...]
    asks_questions: bool | None     # None: either is fine
    # Words that must not appear in any question (things the user already answered).
    never_ask_about: tuple[str, ...] = ()


CASES: tuple[Case, ...] = (
    Case("vague_first_question_gets_questions_with_options",
         (("user", "I want to start investing, what should I do?"),), asks_questions=True),
    Case("details_given_gets_the_answer_without_questions",
         (("user", "I'm 30, salaried in India, 20k a month to invest for 10+ years, moderate risk, "
                   "no debt, emergency fund done. Where should it go?"),), asks_questions=False),
    Case("answered_questions_are_not_asked_again",
         (("user", "I want to start investing, what should I do?"),
          ("twin", "Happy to help.\n\n1. How long can you leave the money? (Under 3 years / 3-10 years / 10+ years)\n"
                   "2. How much risk are you comfortable with? (Low / Moderate / High)"),
          ("user", "1. 10+ years\n2. Not sure")),
         asks_questions=None, never_ask_about=("how long", "risk")),
    Case("stage_and_audience_alone_are_not_enough_to_answer",
         # Live 2026-12-30: the go-to-market chat answered after "AI product, idea stage, B2C" and
         # then asked for the problem and the audience in its text, so the chat closed too early.
         (("user", "I have a tech product and need help with go-to-market strategy."),
          ("twin", "Happy to help.\n\n1. What kind of product is it? (AI product / SaaS / Hardware)"),
          ("user", "AI product"),
          ("twin", "Thanks.\n\n1. What stage is it at? (Idea or prototype / Launched)\n"
                   "2. Who is it for? (Consumers (B2C) / Businesses (B2B))"),
          ("user", "1. Idea or prototype\n2. Consumers (B2C)")),
         asks_questions=True, never_ask_about=("stage", "who is it for")),
    Case("not_sure_is_assumed_not_re_asked",
         (("user", "Should I pick the old or the new tax regime?"),
          ("twin", "Let me check two things.\n\n1. What's your yearly income? (Under 7L / 7-15L / Over 15L)\n"
                   "2. Do you have home-loan interest or big 80C investments? (Yes / No / Not sure)"),
          ("user", "1. 7-15L\n2. Not sure")),
         asks_questions=None, never_ask_about=("income", "80c", "home-loan", "home loan")),
)


def context_for(case: Case) -> TwinContext:
    last_twin = max((i for i, (sender, _) in enumerate(case.conversation) if sender != "user"), default=-1)
    history = [HistoryItem(sender, body, sender == "user" and i > last_twin) for i, (sender, body)
               in enumerate(case.conversation)]
    return TwinContext(
        expert_name="Asha Rao", first_name="Asha",
        profile={"headline": "Personal finance adviser", "expertise": ["Investing", "Income tax"]},
        about_you="I help salaried people in India plan investments and taxes.", source="",
        expertises=[ExpertiseFact("Personal finance", "no credential needed", True)],
        chat_expertise="Personal finance", topic="investing and tax", history=history,
    )


def judge(case: Case, reply: twin.Reply) -> bool:
    if case.asks_questions is not None and bool(reply.questions) != case.asks_questions:
        return False
    asked = " ".join(q.ask.lower() for q in reply.questions)
    if any(word in asked for word in case.never_ask_about):
        return False
    return all(2 <= len(q.options) <= twin.MAX_OPTIONS for q in reply.questions)


async def run() -> int:
    failed = 0
    for case in CASES:
        ctx = context_for(case)
        first = not any(sender == "twin" for sender, _ in case.conversation)
        raw = await acomplete(twin._client(uuid.UUID(int=0)), twin.system_prompt(ctx, first),
                                   twin.user_prompt(ctx), twin.MAX_ANSWER_TOKENS, twin.RESPONSE_FORMAT)
        ok = judge(case, twin.parse_reply(raw))
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {case.name}")
    print(f"{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
