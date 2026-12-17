"""Evals for the sign-up's LinkedIn guess (experts/linkedin_guess.py) against the real fast
model: reading a CV, and ranking LinkedIn profiles against it. NOT run in CI or on PRs (no
live evals); run by hand when the prompts or the model change:

    python3 -m wi_super_root.evals_linkedin_guess

No Exa call: each ranking case gives the profiles as search results, so only the model's
judgement is tested. A case passes when the CV facts or the strong/possible/no verdicts match.
Groups: a link written in the CV; no link; the right person among namesakes; initials and
titles ("Dr A. Rao"); nobody matching; company pages are never candidates.
"""
import asyncio
import uuid
from dataclasses import dataclass, field

from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.answers.write import exa
from wi_super_root.experts import linkedin_guess

USER_ID = uuid.UUID("d15247a2-f4da-468b-b3f0-a7d377653d6a")


@dataclass(frozen=True)
class ReadCase:
    name: str
    cv: str
    linkedin: str            # the profile link the CV holds, "" when none
    employer_has: str = ""   # a word the current employer must contain


@dataclass(frozen=True)
class RankCase:
    name: str
    person: dict[str, object]
    profiles: list[tuple[str, str]]                       # (url, title as the search shows it)
    strong: list[int] = field(default_factory=list)       # indexes expected "strong"
    rejected: list[int] = field(default_factory=list)     # indexes that must not come back


READ_CASES = [
    ReadCase("cv with a profile link", "Dr Ananya Rao\nPaediatrician, Manipal Hospital, Bengaluru\n"
             "linkedin.com/in/ananya-rao-peds | ananya@example.com", "linkedin.com/in/ananya-rao-peds", "Manipal"),
    ReadCase("cv without a link", "Vikram Mehta - Product Manager at Flipkart (2021-now). Earlier: Sales, Unilever.",
             "", "Flipkart"),
    ReadCase("a company page is not a profile link", "Priya Kulkarni, Vet. Clinic: linkedin.com/company/pawcare",
             ""),
]

RANK_CASES = [
    RankCase("the right namesake by employer",
             {"name": "Ananya Rao", "city": "Bengaluru", "title": "Paediatrician", "employer": "Manipal Hospital"},
             [("https://www.linkedin.com/in/ananya-rao-2", "Ananya Rao - Student at Christ University"),
              ("https://www.linkedin.com/in/ananya-rao-peds", "Ananya Rao - Paediatrician - Manipal Hospital")],
             strong=[1]),
    RankCase("initials and a title still match",
             {"name": "Ananya Rao", "city": "Bengaluru", "title": "Paediatrician", "employer": "Manipal Hospital"},
             [("https://www.linkedin.com/in/dr-a-rao", "Dr. A. Rao - Consultant Paediatrician, Manipal Hospitals")],
             strong=[0]),
    RankCase("nobody matching the name",
             {"name": "Kavya Nair", "city": "Kochi", "title": "Chartered Accountant", "employer": ""},
             [("https://www.linkedin.com/in/rahul-verma", "Rahul Verma - Chartered Accountant - Kochi")],
             rejected=[0]),
]


async def _run() -> int:
    failed = 0
    for case in READ_CASES:
        facts = await linkedin_guess._read_cv(case.cv, LLMUsage(Feature.EXPERT_ONBOARDING, USER_ID))
        link = linkedin_guess.profile_url(str(facts.get("linkedin_url") or "")) or ""
        ok = case.linkedin in link if case.linkedin else not link
        ok = ok and (case.employer_has.lower() in str(facts.get("employer") or "").lower())
        failed += not ok
        print(("PASS " if ok else "FAIL ") + case.name, facts)
    for rank_case in RANK_CASES:
        results = [exa.ExaResult(url=u, title=t, published=None, passages=t) for u, t in rank_case.profiles]
        found = await linkedin_guess._rank(rank_case.person, results, LLMUsage(Feature.EXPERT_ONBOARDING, USER_ID))
        urls = {c.url: c.match for c in found}
        ok = all(urls.get(rank_case.profiles[i][0]) == "strong" for i in rank_case.strong)
        ok = ok and all(rank_case.profiles[i][0] not in urls for i in rank_case.rejected)
        failed += not ok
        print(("PASS " if ok else "FAIL ") + rank_case.name, urls)
    return failed


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
