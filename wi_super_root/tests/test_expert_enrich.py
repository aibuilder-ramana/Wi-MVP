"""Evidence merging for the expert onboarding About You record."""
import json
import uuid

from wi_super_root.agent.answers.write import exa
from wi_super_root.experts import enrich


async def test_merges_submitted_and_public_evidence_with_the_fast_model(monkeypatch):
    result = exa.ExaResult(
        url="https://example.test/swapna", title="Swapna's public profile",
        published=None, passages="Platform engineering leader",
    )
    asked: dict = {}

    async def search(query, **kwargs):
        asked["query"] = query
        asked["country"] = kwargs["country"]
        return [result]

    async def complete(_client, _system, prompt, *_args):
        asked["prompt"] = json.loads(prompt)
        return json.dumps({
            "summary": "I help teams build platforms.", "headline": "Platform engineer",
            "location": "New York", "experience": ["Acme, Staff Engineer"],
            "education": [], "skills": ["Kubernetes"], "certifications": ["CKA"],
            "public_profiles": [{"url": result.url, "label": "Portfolio", "title": result.title}],
        })

    monkeypatch.setattr(enrich.exa, "search", search)
    monkeypatch.setattr(enrich, "fast_client", lambda _usage: object())
    monkeypatch.setattr(enrich, "acomplete", complete)

    details = await enrich.enrich(
        name="Swapna Swargam", city="New York", country="US",
        linkedin_url="https://linkedin.com/in/swapna", linkedin={"headline": "Platform engineer"},
        resume_text="Built internal developer platforms", user_id=uuid.uuid4(),
    )

    assert asked["query"].startswith("Pages about Swapna Swargam, Platform engineer in New York: their own website")
    assert asked["country"] == "US"
    assert asked["prompt"]["resume_text"] == "Built internal developer platforms"
    assert "Platform engineering leader" in asked["prompt"]["public_web_evidence"]
    assert details["skills"] == ["Kubernetes"]
    assert details["public_profiles"][0]["url"] == result.url


async def test_provider_failures_return_linkedin_fallback(monkeypatch):
    async def search(*_args, **_kwargs):
        raise exa.ExaUnavailable("down")

    async def complete(*_args, **_kwargs):
        raise RuntimeError("model down")

    monkeypatch.setattr(enrich.exa, "search", search)
    monkeypatch.setattr(enrich, "fast_client", lambda _usage: object())
    monkeypatch.setattr(enrich, "acomplete", complete)

    details = await enrich.enrich(
        name="Swapna Swargam", city="Pune", country="IN",
        linkedin_url="https://linkedin.com/in/swapna",
        linkedin={
            "headline": "Platform leader", "summary": "I build developer platforms.",
            "skills": ["Kubernetes"],
            "work_experience": [{"title": "Founder", "company": "Wi", "dates": "2025-present"}],
            "education": [],
        },
        resume_text="", user_id=uuid.uuid4(),
    )

    assert details["summary"] == "I build developer platforms."
    assert details["experience"] == ["Founder, Wi, 2025-present"]
    assert details["public_profiles"] == [{
        "url": "https://linkedin.com/in/swapna", "label": "LinkedIn", "title": "Platform leader",
    }]


async def test_the_search_says_who_the_person_is_and_what_pages_we_want(monkeypatch):
    # Owner, 2026-12-18: the one search is a description - role and employer from LinkedIn,
    # else read from the CV - then the pages we expect about them.
    from llm_gateway.usage import Feature, LLMUsage

    usage = LLMUsage(Feature.EXPERT_ONBOARDING, uuid.uuid4())
    query = await enrich.search_query("Ananya Rao", "Bengaluru", {
        "headline": "Paediatrician", "work_experience": [{"company": "Manipal Hospital"}]}, "", usage)
    assert query.startswith("Pages about Ananya Rao, Paediatrician at Manipal Hospital in Bengaluru:")
    assert "directory listings" in query and "articles or papers they wrote" in query

    async def cv(_text, _usage):
        return {"title": "Chartered Accountant", "employer": "Deloitte"}

    monkeypatch.setattr(enrich, "_cv_facts", cv)
    query = await enrich.search_query("Kavya Nair", "Kochi", {}, "Kavya Nair, CA, Deloitte", usage)
    assert query.startswith("Pages about Kavya Nair, Chartered Accountant at Deloitte in Kochi:")
    assert (await enrich.search_query("Kavya Nair", "", {}, "", usage)).startswith("Pages about Kavya Nair: ")
