"""wi_linkedin V3 (providers.py): DataMagnet first, Reverse Contact as the
hedge after a head start and as the fallback, the first profile wins. The
providers are faked at the HTTP edge (httpx.MockTransport); timings are
real but short (the head start is a few hundredths of a second).

Lives in wi_connectors/tests (not wi_linkedin/tests) so CI runs it.
"""
import asyncio
import json
import time
import uuid

import httpx
import pytest

from wi_connectors.wi_linkedin import LinkedInLookupUnavailable, lookup_linkedin_profile
from wi_connectors.wi_linkedin.config import LinkedInConfig
from wi_connectors.wi_linkedin.providers import (
    datamagnet_date,
    datamagnet_date_obj,
    date_range,
    lookup_with_providers,
    reverse_contact_date,
)

URL = "https://www.linkedin.com/in/jane-doe-123/"
USER = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Trimmed from real responses (2026-12-05), with a fictional person.
DATAMAGNET_PERSON = {
    "username": "jane-doe-123", "full_name": "Jane Doe", "profile_headline": "Tech Lead",
    "location": "Greater Buenos Aires", "description": "I build things.",
    "skills": ["Python", "Odoo"],
    "experience": [
        {"company_name": "Andes IT", "job_title": "Jefe técnico", "job_started_on": "6-2025",
         "job_ended_on": "", "job_still_working": True},
        {"company_name": "Panda", "job_title": "Web developer", "job_started_on": "9-2020",
         "job_ended_on": "11-2023", "job_still_working": False},
    ],
    "education": [
        {"university_name": "UNSa", "degree": "Ingeniería", "fields_of_study": ["Ingeniería industrial"],
         "started_on": {"month": 3, "year": 2016}, "ended_on": {"month": 0, "year": 0}, "is_current": None},
    ],
}
REVERSE_PERSON = {
    "publicId": "jane-doe-123", "firstName": "Jane", "lastName": "Doe", "headline": "Tech Lead",
    "summary": "I build things.", "skills": ["Python"],
    "location": {"city": "Santiago", "country": "Chile", "rawLocation": "Santiago Metropolitan Area"},
    "experience": [
        {"title": "Head of IT", "companyName": "FMF Group",
         "startEndDate": {"start": "2023-11-01T00:00:00.000Z", "end": None}},
    ],
    "education": [
        {"degreeName": "Ingeniería", "fieldOfStudy": "Ingeniería industrial", "schoolName": "UNSa",
         "startEndDate": {"start": "2016-03-01T00:00:00.000Z", "end": None}},
    ],
}


def settings(**overrides: object) -> LinkedInConfig:
    values = {
        "LINKEDIN_PROVIDER": "datamagnet", "LINKEDIN_DATAMAGNET_API_KEY": "dm-key",
        "LINKEDIN_REVERSE_CONTACT_API_KEY": "rc-key",
        "LINKEDIN_HEDGE_AFTER_SECONDS": 0.05, "LINKEDIN_LOOKUP_TIMEOUT_SECONDS": 1.0,
    }
    values.update(overrides)
    return LinkedInConfig(**values)


class Providers:
    """Scripted fake of both APIs. Each value is (delay_seconds, status, body)."""

    def __init__(self, *, datamagnet=None, reverse_cache=None, reverse_live=None):
        self.datamagnet = datamagnet
        self.reverse_cache = reverse_cache
        self.reverse_live = reverse_live
        self.calls: list[str] = []
        self.datamagnet_requests: list[httpx.Request] = []

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "api.datamagnet.co":
            self.calls.append("datamagnet")
            self.datamagnet_requests.append(request)
            scripted = self.datamagnet
        elif path == "/v2/fetch/persons":
            self.calls.append("reverse_cache")
            scripted = self.reverse_cache
        elif path == "/v2/fetch/persons/live":
            self.calls.append("reverse_live")
            return httpx.Response(202, json={"success": True, "data": {"status": "created", "pollUrl": "/v2/webhooks/w1"}})
        elif path == "/v2/webhooks/w1":
            self.calls.append("reverse_live_poll")
            scripted = self.reverse_live
        else:
            raise AssertionError(f"unexpected request {request.url}")
        if scripted is None:
            raise AssertionError(f"{host}{path} was not expected to be called")
        delay, status, body = scripted
        await asyncio.sleep(delay)
        return httpx.Response(status, json=body)


async def run(fake: Providers, **overrides: object):
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as client:
        return await lookup_with_providers(URL, settings=settings(**overrides), client=client)


def dm_found(delay: float = 0.0):
    return (delay, 200, {"message": DATAMAGNET_PERSON, "credit_used": 1})


def rc_found(delay: float = 0.0):
    return (delay, 200, {"success": True, "data": REVERSE_PERSON})


DM_NOT_FOUND = (0.0, 200, {"message": {"error": "Person does not exist."}, "credit_used": 1,
                           "found": False, "error_code": "profile_not_found"})
RC_404 = (0.0, 404, {"success": False, "data": None, "error": {"code": "REQUEST_ERROR"}})


async def test_datamagnet_profile_keeps_the_stored_shape_and_reverse_is_never_called():
    fake = Providers(datamagnet=dm_found())

    profile = await run(fake)

    assert fake.calls == ["datamagnet"]
    sent = fake.datamagnet_requests[0]
    assert sent.headers["authorization"] == "Bearer dm-key"
    assert json.loads(sent.content) == {"url": URL, "use_cache": "if-present"}
    assert profile.found and profile.source == "datamagnet"
    assert profile.name == "Jane Doe" and profile.headline == "Tech Lead"
    assert profile.location == "Greater Buenos Aires" and profile.summary == "I build things."
    assert [e.model_dump() for e in profile.work_experience] == [
        {"company": "Andes IT", "title": "Jefe técnico", "dates": "Jun 2025 – Present"},
        {"company": "Panda", "title": "Web developer", "dates": "Sep 2020 – Nov 2023"},
    ]
    assert [e.model_dump() for e in profile.education] == [
        {"school": "UNSa", "degree": "Ingeniería, Ingeniería industrial", "dates": "Mar 2016"},
    ]
    assert profile.skills == ["Python", "Odoo"]
    assert profile.raw_snippet is None


async def test_datamagnet_not_found_ends_the_lookup_without_reverse():
    fake = Providers(datamagnet=DM_NOT_FOUND)

    profile = await run(fake)

    assert fake.calls == ["datamagnet"]
    assert profile.found is False and profile.source == "datamagnet"


async def test_slow_datamagnet_starts_reverse_cache_and_the_first_profile_wins():
    fake = Providers(datamagnet=dm_found(delay=0.5), reverse_cache=rc_found())

    started = time.monotonic()
    profile = await run(fake)

    assert profile.source == "reverse_contact"
    assert profile.name == "Jane Doe" and profile.location == "Santiago Metropolitan Area"
    assert profile.work_experience[0].dates == "Nov 2023 – Present"
    assert profile.education[0].dates == "Mar 2016"  # an open end isn't "Present" in education
    assert time.monotonic() - started < 0.4          # didn't wait for DataMagnet


async def test_slow_datamagnet_still_wins_when_reverse_cache_does_not_have_the_profile():
    fake = Providers(datamagnet=dm_found(delay=0.2), reverse_cache=RC_404)

    profile = await run(fake)

    assert fake.calls == ["datamagnet", "reverse_cache"]
    assert profile.found and profile.source == "datamagnet"


async def test_datamagnet_error_starts_reverse_at_once_without_waiting_for_the_head_start():
    fake = Providers(datamagnet=(0.0, 500, {"message": "boom"}), reverse_cache=rc_found())

    started = time.monotonic()
    profile = await run(fake, LINKEDIN_HEDGE_AFTER_SECONDS=0.5)

    assert profile.source == "reverse_contact"
    assert time.monotonic() - started < 0.4


async def test_out_of_credits_on_datamagnet_falls_back_to_reverse():
    fake = Providers(datamagnet=(0.0, 402, {"message": "Insufficient credits"}), reverse_cache=rc_found())

    assert (await run(fake)).source == "reverse_contact"


async def test_datamagnet_down_and_reverse_cache_miss_go_to_reverse_live():
    fake = Providers(datamagnet=(0.0, 503, {}), reverse_cache=RC_404,
                     reverse_live=(0.0, 200, {"success": True, "data": {"status": "succeeded", "result": REVERSE_PERSON}}))

    profile = await run(fake)

    assert fake.calls == ["datamagnet", "reverse_cache", "reverse_live", "reverse_live_poll"]
    assert profile.found and profile.source == "reverse_contact_live"


async def test_reverse_live_saying_not_found_is_not_found():
    fake = Providers(datamagnet=(0.0, 503, {}), reverse_cache=RC_404,
                     reverse_live=(0.0, 200, {"success": True, "data": {"status": "errored", "errorCode": "person-not-found"}}))

    profile = await run(fake)

    assert profile.found is False and profile.source == "reverse_contact_live"


async def test_both_providers_down_raise_unavailable_not_not_found():
    fake = Providers(datamagnet=(0.0, 500, {}), reverse_cache=(0.0, 503, {}))

    with pytest.raises(LinkedInLookupUnavailable):
        await run(fake)


async def test_a_hung_datamagnet_with_a_reverse_miss_gives_up_at_the_total_timeout():
    fake = Providers(datamagnet=dm_found(delay=5), reverse_cache=RC_404)

    started = time.monotonic()
    with pytest.raises(LinkedInLookupUnavailable):
        await run(fake, LINKEDIN_LOOKUP_TIMEOUT_SECONDS=0.3)

    assert time.monotonic() - started < 1.0
    assert "reverse_live" not in fake.calls  # DataMagnet was slow, not down


async def test_missing_keys_mean_unavailable():
    fake = Providers()

    with pytest.raises(LinkedInLookupUnavailable):
        await run(fake, LINKEDIN_DATAMAGNET_API_KEY="", LINKEDIN_REVERSE_CONTACT_API_KEY="")
    assert fake.calls == []


def test_date_helpers():
    assert datamagnet_date("6-2025") == "Jun 2025"
    assert datamagnet_date("0-2016") == "2016"
    assert datamagnet_date("") is None
    assert datamagnet_date_obj({"month": 0, "year": 0}) is None
    assert datamagnet_date_obj({"month": 12, "year": 2020}) == "Dec 2020"
    assert reverse_contact_date("2016-03-01T00:00:00.000Z") == "Mar 2016"
    assert reverse_contact_date(None) is None
    assert date_range("Jun 2025", None, ongoing=True) == "Jun 2025 – Present"
    assert date_range(None, "Nov 2023", ongoing=False) == "until Nov 2023"
    assert date_range(None, None, ongoing=True) is None


async def test_service_uses_the_mock_provider_without_network(monkeypatch):
    monkeypatch.setattr("wi_connectors.wi_linkedin.service.get_linkedin_settings",
                        lambda: settings(LINKEDIN_PROVIDER="mock"))

    found = await lookup_linkedin_profile(URL, user_id=USER)
    missing = await lookup_linkedin_profile("https://www.linkedin.com/in/not-found-1/", user_id=USER)

    assert found.found and found.source == "mock" and "not a real profile" in (found.headline or "")
    assert missing.found is False


async def test_service_defaults_to_the_llm_search_path(monkeypatch):
    async def fake_search(url, *, user_id):
        return ""

    monkeypatch.setattr("wi_connectors.wi_linkedin.service.get_linkedin_settings",
                        lambda: settings(LINKEDIN_PROVIDER="llm_search"))
    monkeypatch.setattr("wi_connectors.wi_linkedin.service.broad_search", fake_search)

    profile = await lookup_linkedin_profile(URL, user_id=USER)

    assert profile.found is False and profile.source == "llm_search_v2"
