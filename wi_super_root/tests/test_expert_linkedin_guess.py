"""The sign-up's LinkedIn guess (experts/linkedin_guess.py): a link written in the CV, else
one LinkedIn-only search ranked against the CV. Never an invented URL. Model and Exa stubbed."""
import json
import uuid

from wi_super_root.agent.answers.write import exa
from wi_super_root.experts import linkedin_guess

CV = "Dr Ananya Rao. Paediatrician, Manipal Hospital, Bengaluru. MBBS, St John's Medical College."


def _stub(monkeypatch, *, read, rank=None, results=None):
    calls = {"search": [], "complete": 0}

    async def complete(_client, system, prompt, *_args):
        calls["complete"] += 1
        return json.dumps(read if system == linkedin_guess._READ_SYSTEM else rank)

    async def search(query, **kwargs):
        calls["search"].append((query, kwargs.get("include_domains")))
        return results or []

    monkeypatch.setattr(linkedin_guess, "fast_client", lambda _usage: object())
    monkeypatch.setattr(linkedin_guess, "acomplete", complete)
    monkeypatch.setattr(linkedin_guess.exa, "search", search)
    return calls


def _result(url, title):
    return exa.ExaResult(url=url, title=title, published=None, passages=title)


async def test_a_link_written_in_the_cv_is_the_answer_without_a_search(monkeypatch):
    calls = _stub(monkeypatch, read={"linkedin_url": "linkedin.com/in/ananya-rao-peds", "title": "Paediatrician",
                                     "employer": "Manipal Hospital", "colleges": []})
    found = await linkedin_guess.guess(name="Ananya Rao", city="Bengaluru", country="IN", resume_text=CV,
                                       user_id=uuid.uuid4())
    assert [c.as_dict() for c in found] == [{"url": "https://linkedin.com/in/ananya-rao-peds", "name": "Ananya Rao",
                                             "headline": "Paediatrician · Manipal Hospital", "source": "cv",
                                             "match": "strong"}]
    assert calls["search"] == []


async def test_otherwise_one_linkedin_only_search_ranked_against_the_cv(monkeypatch):
    results = [_result("https://in.linkedin.com/in/ananya-r", "Ananya Rao - Paediatrician - Manipal Hospital"),
               _result("https://www.linkedin.com/in/ananya-rao-2", "Ananya Rao - Student"),
               _result("https://www.linkedin.com/company/manipal", "Manipal Hospitals"),
               _result("https://www.linkedin.com/in/someone-else", "Rahul Verma - Doctor")]
    rank = {"matches": [{"index": 3, "match": "no", "name": "Rahul Verma", "headline": "Doctor"},
                        {"index": 1, "match": "possible", "name": "Ananya Rao", "headline": "Student"},
                        {"index": 0, "match": "strong", "name": "Ananya Rao", "headline": "Paediatrician"}]}
    calls = _stub(monkeypatch, read={"linkedin_url": "", "title": "Paediatrician", "employer": "Manipal Hospital",
                                     "colleges": ["St John's"]}, rank=rank, results=results)
    found = await linkedin_guess.guess(name="Ananya Rao", city="Bengaluru", country="IN", resume_text=CV,
                                       user_id=uuid.uuid4())
    assert calls["search"] == [("Ananya Rao Paediatrician Manipal Hospital Bengaluru", ["linkedin.com"])]
    # Strong first, then possible; "no" and the company page never come back.
    assert [(c.url, c.match, c.source) for c in found] == [
        ("https://in.linkedin.com/in/ananya-r", "strong", "search"),
        ("https://www.linkedin.com/in/ananya-rao-2", "possible", "search")]


async def test_nothing_found_or_any_failure_finds_nothing(monkeypatch):
    _stub(monkeypatch, read={"linkedin_url": "", "title": "", "employer": "", "colleges": []}, results=[])
    assert await linkedin_guess.guess(name="Ananya Rao", city="", country=None, resume_text="",
                                      user_id=uuid.uuid4()) == []

    async def down(*_a, **_k):
        raise exa.ExaUnavailable("no key")
    monkeypatch.setattr(linkedin_guess.exa, "search", down)
    assert await linkedin_guess.guess(name="Ananya Rao", city="", country=None, resume_text="",
                                      user_id=uuid.uuid4()) == []


def test_only_personal_profiles_are_candidates():
    assert linkedin_guess.profile_url("https://www.linkedin.com/in/x") == "https://www.linkedin.com/in/x"
    assert linkedin_guess.profile_url("https://www.linkedin.com/company/acme") is None
    assert linkedin_guess.profile_url("https://example.com/in/x") is None
