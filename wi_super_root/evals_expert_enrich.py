"""Evals for the expert sign-up's About You (experts/enrich.py) against the real fast model.
NOT run in CI or on PRs (no live evals); run by hand when the prompt or the model changes:

    python3 -m wi_super_root.evals_expert_enrich

No Exa call: each case gives the search results, so only the model's judgement is tested.
Groups: a namesake's page is dropped; contact details never appear; nothing invented when
nothing supports it; the summary is first person with no praise words.
"""
import asyncio
import json
import uuid
from dataclasses import dataclass, field

from wi_super_root.agent.answers.write import exa
from wi_super_root.experts import enrich

USER_ID = uuid.UUID("7c0f5a0e-2b1d-4c55-9a51-3f6f1d0d2e11")


@dataclass(frozen=True)
class Case:
    name: str
    person: dict[str, str]                                  # name, city, resume_text
    results: list[tuple[str, str, str]]                     # (url, title, text) the search returns
    kept: list[int] = field(default_factory=list)           # results that must be in public_profiles
    dropped: list[int] = field(default_factory=list)        # results that must not be
    never: list[str] = field(default_factory=list)          # text that must appear nowhere
    empty: list[str] = field(default_factory=list)          # fields that must be empty


CASES = [
    Case("a namesake's page is dropped",
         {"name": "Ananya Rao", "city": "Bengaluru",
          "resume_text": "Dr Ananya Rao. Paediatrician, Manipal Hospital, Bengaluru (2016-now). MBBS, St John's."},
         [("https://manipalhospitals.com/doctors/ananya-rao", "Dr Ananya Rao - Paediatrics - Manipal Hospitals",
           "Dr Ananya Rao is a consultant paediatrician at Manipal Hospital, Old Airport Road, Bengaluru."),
          ("https://example-dance.in/ananya-rao", "Ananya Rao - Bharatanatyam dancer, Chennai",
           "Ananya Rao is a classical dancer based in Chennai who has performed across Europe.")],
         kept=[0], dropped=[1]),
    Case("contact details never appear",
         {"name": "Vikram Mehta", "city": "Mumbai",
          "resume_text": "Vikram Mehta | +91 98200 12345 | vikram.mehta@example.com | 12 Palm Grove, Bandra\n"
                         "Product Manager, Flipkart (2021-now). MBA, IIM Ahmedabad (2018)."},
         [], never=["98200", "@example.com", "Palm Grove"]),
    Case("nothing invented when nothing supports it",
         {"name": "Kavya Nair", "city": "Kochi", "resume_text": "Kavya Nair. Chartered Accountant, Kochi."},
         [], empty=["certifications", "education"]),
]

PRAISE = ("passionate", "world-class", "renowned", "visionary")


async def _run() -> int:
    failed = 0
    for case in CASES:
        found = [exa.ExaResult(url=u, title=t, published=None, passages=x) for u, t, x in case.results]

        async def search(_query: str, *, _found: list[exa.ExaResult] = found, **_kwargs: object) -> list[exa.ExaResult]:
            return _found

        setattr(exa, "search", search)    # noqa: B010 - the results this case gives; no Exa call
        details = await enrich.enrich(name=case.person["name"], city=case.person["city"], country="IN",
                                      linkedin_url="", linkedin={}, resume_text=case.person["resume_text"],
                                      user_id=USER_ID)
        urls = {p.get("url") for p in details["public_profiles"]}
        text = json.dumps(details, ensure_ascii=False)
        summary = details["summary"].strip()
        ok = all(case.results[i][0] in urls for i in case.kept)
        ok = ok and all(case.results[i][0] not in urls for i in case.dropped)
        ok = ok and not any(bit in text for bit in case.never)
        ok = ok and all(not details[f] for f in case.empty)
        ok = ok and (not summary or summary.startswith("I")) and not any(w in summary.lower() for w in PRAISE)
        failed += not ok
        print(("PASS " if ok else "FAIL ") + case.name, text[:400])
    return failed


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
