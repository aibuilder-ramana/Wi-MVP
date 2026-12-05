"""V3 (2026-12-05): read a LinkedIn profile by URL from a data provider,
instead of V2's search-grounded LLM (search.py + extractor.py).

Why V3: tested on real profiles (martin-docs/linkedin-url-service), V2's
web search does not read LinkedIn. When the profile isn't indexed it fills
in from other sites or from namesakes - once it returned a different
person's whole career - and the same URL gives different answers on
different runs. Data providers look the profile up by its URL slug and
return it already structured, so there is no LLM step at all.

How a lookup runs (everything from cache, for speed: we accept that a
cached profile can miss a recent change):
1. DataMagnet starts first (use_cache=if-present: cache of any age, a live
   fetch only when it has no copy).
2. If DataMagnet hasn't answered after hedge_after_seconds, or answers
   with an error (down, out of credits, bad key), Reverse Contact's cache
   starts too. DataMagnet keeps running: the first one to bring a profile
   wins and the other is cancelled.
3. "Not found" only ends the race when DataMagnet says it: DataMagnet
   fetches live when it has no copy, so its "Person does not exist" is an
   answer. Reverse Contact's 404 only means "not in our database".
4. Last resort: if DataMagnet really failed (not just slow) and Reverse
   Contact's cache doesn't have the profile, Reverse Contact's live fetch
   (2 credits, ~3 s) is tried.
5. Past lookup_timeout_seconds with no answer, LinkedInLookupUnavailable:
   retryable, never reported as "not found".

Providers never raise: every network or format problem becomes a Failed
outcome, so the race above is the only place that decides. Logs carry
provider, outcome and timing, never the URL or profile data (PII).
"""
import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import LinkedInConfig
from .schemas import EducationEntry, LinkedInLookupUnavailable, LinkedInProfile, WorkExperienceEntry

logger = logging.getLogger("wi_connectors.wi_linkedin.providers")

DATAMAGNET_URL = "https://api.datamagnet.co/api/v1/person"
REVERSE_CONTACT_BASE = "https://api.reversecontact.com"
# Reverse Contact's cache answers in well under a second (P99 2.7 s per its
# docs); its long-poll for the live result waits at most this per request.
_REVERSE_CACHE_TIMEOUT_S = 10.0
_REVERSE_LIVE_POLL_WAIT_S = 20

SOURCE_DATAMAGNET = "datamagnet"
SOURCE_REVERSE_CONTACT = "reverse_contact"
SOURCE_REVERSE_CONTACT_LIVE = "reverse_contact_live"
SOURCE_MOCK = "mock"


@dataclass(frozen=True)
class Found:
    profile: LinkedInProfile


@dataclass(frozen=True)
class NotFound:
    reason: str


@dataclass(frozen=True)
class Failed:
    reason: str


Outcome = Found | NotFound | Failed


# ---------------------------------------------------------------- dates

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _month_year(month: int | None, year: int | None) -> str | None:
    """"Jun 2025", or "2025" when the month is unknown (0 or missing)."""
    if not year:
        return None
    if month and 1 <= month <= 12:
        return f"{_MONTHS[month - 1]} {year}"
    return str(year)


def date_range(start: str | None, end: str | None, *, ongoing: bool) -> str | None:
    """The `dates` text the stored profile has always used (V2 wrote it as
    free text): "Jun 2025 – Present", "Sep 2020 – Nov 2023", "2016"."""
    if start and end:
        return f"{start} – {end}"
    if start:
        return f"{start} – Present" if ongoing else start
    if end:
        return f"until {end}"
    return None


def datamagnet_date(text: Any) -> str | None:
    """DataMagnet's experience dates: "6-2025", "0-2016" (year only), ""."""
    if not isinstance(text, str) or "-" not in text:
        return None
    month, _, year = text.partition("-")
    try:
        return _month_year(int(month), int(year))
    except ValueError:
        return None


def datamagnet_date_obj(value: Any) -> str | None:
    """DataMagnet's education dates: {"month": 3, "year": 2016}, zeros when unknown."""
    if not isinstance(value, dict):
        return None
    try:
        return _month_year(int(value.get("month") or 0), int(value.get("year") or 0))
    except (TypeError, ValueError):
        return None


def reverse_contact_date(text: Any) -> str | None:
    """Reverse Contact's dates: ISO "2016-03-01T00:00:00.000Z", or null."""
    if not isinstance(text, str) or len(text) < 7:
        return None
    try:
        return _month_year(int(text[5:7]), int(text[:4]))
    except ValueError:
        return None


# ---------------------------------------------------------------- mapping


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _join(*parts: Any) -> str | None:
    return ", ".join(p for p in (_text(x) for x in parts) if p) or None


def _skills(value: Any) -> list[str]:
    if isinstance(value, str):
        return [s.strip() for s in value.split(",") if s.strip()]
    if isinstance(value, list):
        names = [s if isinstance(s, str) else (s.get("name") if isinstance(s, dict) else None) for s in value]
        return [n.strip() for n in names if isinstance(n, str) and n.strip()]
    return []


def from_datamagnet(url: str, person: dict[str, Any]) -> LinkedInProfile:
    jobs = [
        WorkExperienceEntry(
            company=_text(job.get("company_name")),
            title=_text(job.get("job_title")),
            dates=date_range(
                datamagnet_date(job.get("job_started_on")), datamagnet_date(job.get("job_ended_on")),
                ongoing=bool(job.get("job_still_working") or job.get("is_current")),
            ),
        )
        for job in person.get("experience") or [] if isinstance(job, dict)
    ]
    schools = [
        EducationEntry(
            school=_text(edu.get("university_name")),
            degree=_join(edu.get("degree"), *(edu.get("fields_of_study") or [])),
            dates=date_range(
                datamagnet_date_obj(edu.get("started_on")), datamagnet_date_obj(edu.get("ended_on")),
                ongoing=bool(edu.get("is_current")),
            ),
        )
        for edu in person.get("education") or [] if isinstance(edu, dict)
    ]
    return LinkedInProfile(
        linkedin_url=url, found=True, source=SOURCE_DATAMAGNET,
        name=_text(person.get("full_name")),
        headline=_text(person.get("profile_headline")),
        location=_text(person.get("location")),
        work_experience=jobs, education=schools,
        skills=_skills(person.get("skills")),
        summary=_text(person.get("description")),
    )


def from_reverse_contact(url: str, person: dict[str, Any], *, source: str) -> LinkedInProfile:
    def dates(item: dict[str, Any], *, open_end_is_ongoing: bool) -> str | None:
        span = item.get("startEndDate") or {}
        start, end = reverse_contact_date(span.get("start")), reverse_contact_date(span.get("end"))
        # In experience a null end means "still there"; in education it just isn't stated.
        return date_range(start, end, ongoing=open_end_is_ongoing and bool(start) and not span.get("end"))

    jobs = [
        WorkExperienceEntry(company=_text(job.get("companyName")), title=_text(job.get("title")),
                            dates=dates(job, open_end_is_ongoing=True))
        for job in person.get("experience") or [] if isinstance(job, dict)
    ]
    schools = [
        EducationEntry(school=_text(edu.get("schoolName")), degree=_join(edu.get("degreeName"), edu.get("fieldOfStudy")),
                       dates=dates(edu, open_end_is_ongoing=False))
        for edu in person.get("education") or [] if isinstance(edu, dict)
    ]
    location = person.get("location")
    if not isinstance(location, dict):
        location = {}
    name = " ".join(p for p in (_text(person.get("firstName")), _text(person.get("lastName"))) if p)
    return LinkedInProfile(
        linkedin_url=url, found=True, source=source,
        name=name or None,
        headline=_text(person.get("headline")),
        location=_text(location.get("rawLocation")) or _join(location.get("city"), location.get("country")),
        work_experience=jobs, education=schools,
        skills=_skills(person.get("skills")),
        summary=_text(person.get("summary")),
    )


# ---------------------------------------------------------------- providers


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


async def fetch_datamagnet(url: str, *, settings: LinkedInConfig, client: httpx.AsyncClient) -> Outcome:
    if not settings.datamagnet_api_key:
        return Failed("datamagnet: no api key")
    try:
        response = await client.post(
            DATAMAGNET_URL,
            headers={
                "Authorization": f"Bearer {settings.datamagnet_api_key}",
                # Lets DataMagnet answer before we give up, instead of
                # finishing (and charging) after we stopped listening.
                "X-Request-Timeout": str(int(settings.lookup_timeout_seconds)),
            },
            json={"url": url, "use_cache": "if-present"},
            timeout=settings.lookup_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        return Failed(f"datamagnet: {type(exc).__name__}")
    body = _json(response)
    if response.status_code != 200:
        return Failed(f"datamagnet: HTTP {response.status_code}")
    # Verified 2026-12-05: a profile that doesn't exist is HTTP 200 with
    # found=false and error_code=profile_not_found (and still 1 credit).
    if body.get("found") is False or body.get("error_code") == "profile_not_found":
        return NotFound("datamagnet: profile_not_found")
    person = body.get("message")
    if not isinstance(person, dict) or not (person.get("full_name") or person.get("username")):
        return Failed("datamagnet: unexpected body")
    return Found(from_datamagnet(url, person))


def _reverse_contact_headers(settings: LinkedInConfig) -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.reverse_contact_api_key}"}


async def fetch_reverse_contact_cache(url: str, *, settings: LinkedInConfig, client: httpx.AsyncClient) -> Outcome:
    if not settings.reverse_contact_api_key:
        return Failed("reverse_contact: no api key")
    try:
        response = await client.post(
            f"{REVERSE_CONTACT_BASE}/v2/fetch/persons", headers=_reverse_contact_headers(settings),
            json={"url": url}, timeout=_REVERSE_CACHE_TIMEOUT_S,
        )
    except httpx.HTTPError as exc:
        return Failed(f"reverse_contact: {type(exc).__name__}")
    # 404: not in their database (free). 422: not a URL they accept. 451: the
    # person opted out under GDPR/CCPA. None of these is worth retrying.
    if response.status_code in (404, 422, 451):
        return NotFound(f"reverse_contact: HTTP {response.status_code}")
    body = _json(response)
    person = body.get("data")
    if response.status_code != 200 or not body.get("success") or not isinstance(person, dict):
        return Failed(f"reverse_contact: HTTP {response.status_code}")
    return Found(from_reverse_contact(url, person, source=SOURCE_REVERSE_CONTACT))


async def fetch_reverse_contact_live(url: str, *, settings: LinkedInConfig, client: httpx.AsyncClient) -> Outcome:
    """Async on their side: create the task, then long-poll its result.
    Bounded by the caller (the race cancels it at the deadline)."""
    if not settings.reverse_contact_api_key:
        return Failed("reverse_contact_live: no api key")
    headers = _reverse_contact_headers(settings)
    try:
        created = await client.post(f"{REVERSE_CONTACT_BASE}/v2/fetch/persons/live", headers=headers,
                                    json={"url": url}, timeout=_REVERSE_CACHE_TIMEOUT_S)
        data = _json(created).get("data") or {}
        poll = data.get("pollUrl") or (f"/v2/webhooks/{data['webhookId']}" if data.get("webhookId") else None)
        if created.status_code not in (200, 202) or not poll:
            return Failed(f"reverse_contact_live: HTTP {created.status_code}")
        while True:
            polled = await client.get(f"{REVERSE_CONTACT_BASE}{poll}", headers=headers,
                                      params={"wait": _REVERSE_LIVE_POLL_WAIT_S},
                                      timeout=_REVERSE_LIVE_POLL_WAIT_S + 10)
            if polled.status_code != 200:
                return Failed(f"reverse_contact_live: poll HTTP {polled.status_code}")
            task = _json(polled).get("data") or {}
            status = task.get("status")
            if status == "succeeded":
                person = task.get("result")
                if not isinstance(person, dict):
                    return Failed("reverse_contact_live: no result")
                return Found(from_reverse_contact(url, person, source=SOURCE_REVERSE_CONTACT_LIVE))
            if status in ("errored", "failed"):
                # Their docs name it person-not-found; their example payload says data-not-found.
                if task.get("errorCode") in ("person-not-found", "data-not-found"):
                    return NotFound("reverse_contact_live: person-not-found")
                return Failed(f"reverse_contact_live: {task.get('errorCode') or status}")
    except httpx.HTTPError as exc:
        return Failed(f"reverse_contact_live: {type(exc).__name__}")


# ---------------------------------------------------------------- the race


class _Race:
    """One lookup's state. run() waits; on_answer() decides what an answer
    means; start_followups() decides who to call next."""

    def __init__(self, url: str, settings: LinkedInConfig, client: httpx.AsyncClient) -> None:
        self.url, self.settings, self.client = url, settings, client
        self.loop = asyncio.get_running_loop()
        self.started = self.loop.time()
        self.deadline = self.started + settings.lookup_timeout_seconds
        self.hedge_at = self.started + settings.hedge_after_seconds
        self.datamagnet = self.launch(SOURCE_DATAMAGNET, fetch_datamagnet)
        self.reverse_cache: asyncio.Task[Outcome] | None = None
        self.reverse_live: asyncio.Task[Outcome] | None = None
        self.pending: set[asyncio.Task[Outcome]] = {self.datamagnet}
        self.datamagnet_failed = self.reverse_cache_missed = False

    def launch(self, name: str, fetch: Any) -> "asyncio.Task[Outcome]":
        return asyncio.create_task(fetch(self.url, settings=self.settings, client=self.client), name=name)

    def elapsed_ms(self) -> int:
        return int((self.loop.time() - self.started) * 1000)

    def not_found(self, source: str) -> LinkedInProfile:
        return LinkedInProfile(linkedin_url=self.url, found=False, source=source)

    def on_answer(self, task: "asyncio.Task[Outcome]") -> LinkedInProfile | None:
        """The lookup's result if this answer settles it, else None."""
        outcome = task.result()
        logger.info("linkedin provider answered", extra={
            "provider": task.get_name(), "outcome": type(outcome).__name__,
            "reason": getattr(outcome, "reason", None), "ms": self.elapsed_ms(),
        })
        if isinstance(outcome, Found):
            return outcome.profile
        if task is self.datamagnet:
            if isinstance(outcome, NotFound):
                return self.not_found(SOURCE_DATAMAGNET)
            self.datamagnet_failed = True
        elif task is self.reverse_cache:
            self.reverse_cache_missed = isinstance(outcome, NotFound)
        elif task is self.reverse_live and isinstance(outcome, NotFound):
            return self.not_found(SOURCE_REVERSE_CONTACT_LIVE)
        return None

    def start_followups(self) -> None:
        if self.reverse_cache is None and (self.datamagnet_failed or self.loop.time() >= self.hedge_at):
            self.reverse_cache = self.launch(SOURCE_REVERSE_CONTACT, fetch_reverse_contact_cache)
            self.pending.add(self.reverse_cache)
        if self.reverse_live is None and self.datamagnet_failed and self.reverse_cache_missed:
            self.reverse_live = self.launch(SOURCE_REVERSE_CONTACT_LIVE, fetch_reverse_contact_live)
            self.pending.add(self.reverse_live)

    async def run(self) -> LinkedInProfile:
        try:
            while self.pending and self.loop.time() < self.deadline:
                # Before the hedge starts, wake up at the head start's end too.
                wake_at = self.deadline if self.reverse_cache is not None else min(self.deadline, self.hedge_at)
                done, self.pending = await asyncio.wait(
                    self.pending, timeout=max(0.0, wake_at - self.loop.time()), return_when=asyncio.FIRST_COMPLETED,
                )
                for task in done:
                    result = self.on_answer(task)
                    if result is not None:
                        return result
                self.start_followups()
        finally:
            for task in self.pending:
                task.cancel()
        logger.warning("linkedin lookup unavailable", extra={
            "ms": self.elapsed_ms(), "datamagnet_failed": self.datamagnet_failed,
            "reverse_cache_missed": self.reverse_cache_missed, "timed_out": self.loop.time() >= self.deadline,
        })
        raise LinkedInLookupUnavailable("no LinkedIn provider answered in time")


async def lookup_with_providers(url: str, *, settings: LinkedInConfig, client: httpx.AsyncClient) -> LinkedInProfile:
    """See the module docstring. Returns a found profile, a found=False
    profile (DataMagnet or Reverse Contact live says it doesn't exist), or
    raises LinkedInLookupUnavailable."""
    return await _Race(url, settings, client).run()


def mock_profile(url: str) -> LinkedInProfile:
    """LINKEDIN_PROVIDER=mock: local runs with no network and no credits.
    A URL with "not-found" in it comes back as found=False."""
    if "not-found" in url:
        return LinkedInProfile(linkedin_url=url, found=False, source=SOURCE_MOCK)
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1] or "demo"
    return LinkedInProfile(
        linkedin_url=url, found=True, source=SOURCE_MOCK,
        name=f"Mock Profile ({slug})", headline="Demo data - not a real profile", location="Nowhere",
        work_experience=[WorkExperienceEntry(company="Example Corp", title="Engineer", dates="Jan 2020 – Present")],
        education=[EducationEntry(school="Example University", degree="BSc", dates="2014 – 2018")],
        skills=["Example skill"], summary="Fake profile returned by LINKEDIN_PROVIDER=mock.",
    )
