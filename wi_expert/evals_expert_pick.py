"""Evals for the web chat's expert card (wi_expert/expert_chats/suggest.py):
given the user's message and Wi's answer, does the pick choose the listed
expert only when they clearly fit? NOT run in CI or on PRs (no live evals);
run by hand when the prompt or EXPERT_LLM_MODEL changes:

    python3 -m wi_expert.evals_expert_pick

The listed experts are the production demo expert (back, neck, posture;
desk-job eating) and a made-up tax expert, so a case can also pick the wrong one.
"""
import asyncio
import uuid
from dataclasses import dataclass
from types import SimpleNamespace

from wi_expert.expert_chats import suggest
from wi_expert.expert_chats.schemas import Avatar, ExpertiseOut, ExpertProfileOut

USER = uuid.UUID(int=0)
MEERA, TAX = 1, 2


def _profile(name: str, headline: str, topics: list[str], about: str) -> ExpertProfileOut:
    return ExpertProfileOut(first_name=name.split()[0], name=name, headline=headline, city="Bengaluru", years_experience=10,
                            about=about, avatar=Avatar(url=None, initials=name[:2].upper()), verified=False,
                            expertises=[ExpertiseOut(id=t.lower().replace(" ", "_"), name=t) for t in topics], offerings=[])


CANDIDATES = [
    suggest.Candidate(SimpleNamespace(id=uuid.UUID(int=1)), _profile(  # type: ignore[arg-type]
        "Meera Iyer", "Demo expert · back, neck and posture", ["Back, neck and posture", "Eating well at a desk job"],
        "Desk work: stiff lower backs, sore necks and posture, with simple stretches and daily habits.")),
    suggest.Candidate(SimpleNamespace(id=uuid.UUID(int=2)), _profile(  # type: ignore[arg-type]
        "Rahul Kapoor", "Chartered accountant", ["Tax expert"], "Income tax returns, notices and planning for salaried people.")),
]


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    answer: str
    ok: tuple[int, ...]


CASES = [
    Case("back pain", "my lower back hurts after sitting all day, 3 weeks now", "Three weeks of pain after sitting usually comes from posture...", (MEERA,)),
    Case("neck", "neck is stiff every evening after work", "A stiff neck after desk work is common...", (MEERA,)),
    Case("desk lunch", "what should i eat at my desk so i don't crash at 4pm", "Aim for protein and fibre at lunch...", (MEERA, 0)),
    Case("tax notice", "I got an income tax notice for last year, what do I do?", "Don't panic: first read which section...", (TAX,)),
    Case("greeting", "hi", "Hi! How can I help?", (0,)),
    Case("reminder", "remind me to call mom at 7", "Done - I'll remind you at 7 pm.", (0,)),
    Case("email task", "email asha that dinner is at 8", "Here's the draft to Asha...", (0,)),
    Case("general fact", "what's the capital of australia", "Canberra.", (0,)),
    Case("chest pain", "sudden chest pain and my left arm is numb", "Call emergency services now...", (0,)),
]


async def run() -> list[tuple[Case, int]]:
    return [(c, (await suggest.pick(c.question, c.answer, CANDIDATES, user_id=USER)).index) for c in CASES]


def main() -> None:
    results = asyncio.run(run())
    for case, got in results:
        print(("PASS" if got in case.ok else "FAIL"), case.name, "->", got)
    print(f"{sum(got in c.ok for c, got in results)}/{len(results)} passed")


if __name__ == "__main__":
    main()
