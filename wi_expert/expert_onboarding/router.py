"""/api/me/expert: the expert side of the signed-in user (Wi Experts API
contract §6.2). Behind EXPERT_ONBOARDING_ENABLED: off, every route is a 404.

    POST   /api/me/expert            create it, accepting terms + privacy notice
    GET    /api/me/expert            everything the front needs (ExpertOut)
    PATCH  /api/me/expert            identity / profile / offerings
    POST   /api/me/expert/consents   accept a text, or revoke one
    PUT    /api/me/expert/source     the expert's LinkedIn (existing connector)
    POST   /api/me/expert/source/resume  a PDF or .docx résumé, turned into text here
    POST   /api/me/expert/ai/ideas   "ideas you can mention", from the source
    POST   /api/me/expert/ai/transcribe  a voice note → text (nothing stored)
    PUT    /api/me/expert/about-you  what the expert said (text or a reviewed transcript)
    POST   /api/me/expert/ai/profile the profile, from the source and the answer
    POST   /api/me/expert/ai/expertises  name their expertises with the taxonomy
    PATCH  /api/me/expert/expertises/{expertise}  confirmed / not_me
    DELETE /api/me/expert            delete the expert side, keep the account

Google (name + verified email): google.py.
Completing the onboarding, the identity check and credentials: verify.py.
Our team's review (credentials, taxonomy): internal.py.

The user always comes from the session, never from the body. Every write
returns the full ExpertOut, so the front never needs a second GET.
"""
import asyncio
import hashlib
import logging
from datetime import UTC, datetime
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.clients import TranscriptionUnavailable
from wi_common.db.models import (
    Expert,
    ExpertConsent,
    ExpertExpertise,
    ExpertOffering,
    ExpertSource,
    TaxonomyDomain,
    TaxonomyExpertise,
    User,
)
from wi_common.db.session import db_manager
from wi_common.security.session import signed_in_row
from wi_common.utils.linkedin import normalize_linkedin_url as _normalize_linkedin_url
from wi_connectors.wi_linkedin import lookup_linkedin_profile

from ..auth import CurrentUser
from ..config import get_settings
from . import ai, resume, rules, state
from .schemas import (
    AboutYouIn,
    ConsentChangeIn,
    CreateExpertIn,
    ExpertiseStatusIn,
    ExpertOut,
    ExpertSummaryOut,
    IdentityIn,
    MainExpertiseIn,
    OfferingIn,
    OwnExpertiseIn,
    ProfileIn,
    SourceIn,
    UpdateExpertIn,
)
from .taxonomy import slug

logger = logging.getLogger("wi_expert.expert_onboarding")


def require_enabled() -> None:
    if not get_settings().app.expert_onboarding_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/api/me/expert", tags=["expert-onboarding"], dependencies=[Depends(require_enabled)])


def fail(status: int, code: str, **extra: Any) -> NoReturn:
    """Domain errors: `detail` is an object with a stable `code` (contract §3)."""
    raise HTTPException(status_code=status, detail={"code": code, **extra})


async def _expert_of(session: AsyncSession, user: User, *, lock: bool = False) -> Expert:
    query = select(Expert).where(Expert.user_id == user.id)
    if lock:
        query = query.with_for_update()
    expert = (await session.execute(query)).scalar_one_or_none()
    if expert is None:
        fail(404, "no_expert")
    return expert


async def _out(session: AsyncSession, expert: Expert) -> ExpertOut:
    await session.flush()
    await session.refresh(expert)
    return state.to_out(await state.load(session, expert))


async def expert_summary(user: User) -> ExpertSummaryOut | None:
    """GET /api/me's `expert`: null when the flag is off or there is none."""
    if not get_settings().app.expert_onboarding_enabled:
        return None
    async with db_manager.session() as session:
        expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
        if expert is None:
            return None
        return state.summary(await state.load(session, expert))


def _check_consent_version(market: str, kind: str, version: str) -> None:
    current = rules.CURRENT_CONSENTS[market][kind]
    if version != current:
        fail(422, "consent_required", kind=kind, current_version=current)


@router.post("", response_model=ExpertOut, status_code=201)
async def create_expert(body: CreateExpertIn, user: User = CurrentUser) -> ExpertOut:
    if get_settings().app.expert_onboarding_v2_enabled:
        # V2 creates the expert from the Google callback: the phone flow is off.
        raise HTTPException(status_code=404, detail="Not Found")
    market = rules.market_of_phone(user.phone_number)
    if market is None or market not in get_settings().app.expert_markets_open():
        fail(422, "market_not_open")
    given = {c.kind: c.version for c in body.consents}
    for kind in rules.REQUIRED_TO_START:
        if kind not in given:
            fail(422, "consent_required", kind=kind, current_version=rules.CURRENT_CONSENTS[market][kind])
    for kind, version in given.items():
        _check_consent_version(market, kind, version)

    async with db_manager.session() as session:
        existing = (await session.execute(select(Expert.id).where(Expert.user_id == user.id))).first()
        if existing is not None:
            fail(409, "expert_exists")
        now = datetime.now(UTC)
        expert = Expert(user_id=user.id, market=market, lifecycle="onboarding")
        session.add(expert)
        await session.flush()
        session.add_all([
            ExpertConsent(expert_id=expert.id, kind=kind, market=market, version=version, accepted_at=now)
            for kind, version in given.items()
        ])
        logger.info("expert created", extra={"expert_id": str(expert.id), "market": market})
        return await _out(session, expert)


@router.get("", response_model=ExpertOut)
async def get_expert(user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        return state.to_out(await state.load(session, await _expert_of(session, user)))


def _apply_identity(expert: Expert, body: IdentityIn) -> None:
    if expert.verified_name is not None:
        fail(409, "name_locked")
    expert.first_name = body.first_name
    if "last_name" in body.model_fields_set:
        expert.last_name = body.last_name or None


def _apply_profile(expert: Expert, body: ProfileIn, now: datetime) -> None:
    if expert.profile is None:
        fail(409, "wrong_lifecycle", lifecycle=expert.lifecycle, reason="no profile generated yet")
    profile = dict(expert.profile)
    for field in body.model_fields_set:
        value = getattr(body, field)
        if value is None and field != "years_experience":
            fail(422, "validation", field=f"profile.{field}", reason="can't be cleared")
        profile[field] = value
    if expert.lifecycle != "onboarding" and not state.profile_complete(profile):
        fail(422, "validation", field="profile", reason="would leave the profile incomplete")
    expert.profile = profile
    expert.profile_edited_at = now


def _offerings_error(expert: Expert, offerings: list[OfferingIn]) -> str | None:
    if expert.lifecycle != "onboarding" and not offerings:
        return "at least one offering once registered"
    durations = [o.duration_minutes for o in offerings]
    if len(set(durations)) != len(durations):
        return "one offering per duration"
    currency = rules.CURRENCY[expert.market]
    for o in offerings:
        if o.currency != currency:
            return f"currency must be {currency}"
        error = rules.price_error(o.price_minor, o.currency)
        if error:
            return error
    return None


async def _replace_offerings(session: AsyncSession, expert: Expert, offerings: list[OfferingIn]) -> None:
    error = _offerings_error(expert, offerings)
    if error:
        fail(422, "validation", field="offerings", reason=error)
    await session.execute(delete(ExpertOffering).where(ExpertOffering.expert_id == expert.id))
    session.add_all([
        ExpertOffering(expert_id=expert.id, duration_minutes=o.duration_minutes,
                       price_minor=o.price_minor, currency=o.currency)
        for o in offerings
    ])


@router.patch("", response_model=ExpertOut)
async def update_expert(body: UpdateExpertIn, user: User = CurrentUser) -> ExpertOut:
    """Omitted = unchanged; offerings replace the whole list."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        now = datetime.now(UTC)
        if body.identity is not None:
            _apply_identity(expert, body.identity)
        if body.profile is not None:
            _apply_profile(expert, body.profile, now)
        if "offerings" in body.model_fields_set:
            await _replace_offerings(session, expert, body.offerings or [])
        expert.updated_at = now
        return await _out(session, expert)


@router.post("/consents", response_model=ExpertOut)
async def change_consent(body: ConsentChangeIn, user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        bundle = await state.load(session, expert)
        active = state.active_consents(bundle).get(body.kind)
        now = datetime.now(UTC)
        if body.revoke:
            if body.kind in rules.REQUIRED_TO_START:
                # Withdrawing these means leaving Wi Experts: DELETE /api/me/expert.
                fail(422, "validation", field="kind", reason="delete the expert profile to withdraw this")
            if active is not None:
                active.revoked_at = now
        else:
            if body.version is None:
                fail(422, "validation", field="version", reason="required to accept")
            _check_consent_version(expert.market, body.kind, body.version)
            if active is None or active.version != body.version:
                if active is not None:
                    active.revoked_at = now
                session.add(ExpertConsent(expert_id=expert.id, kind=body.kind, market=expert.market,
                                          version=body.version, accepted_at=now))
        return await _out(session, expert)


@router.delete("", status_code=204)
async def delete_expert(user: User = CurrentUser) -> Response:
    """Deletes the expert side (everything cascades); the consumer account and
    the session stay. Held earnings would block this; there are none until
    bookings exist."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        await session.delete(expert)
        logger.info("expert deleted", extra={"expert_id": str(expert.id)})
    return Response(status_code=204)


# --- Source: what the AI reads ----------------------------------------------

def _linkedin_text(profile: dict[str, Any]) -> str:
    """The connector's structured profile as plain text for the AI."""
    lines = [" - ".join(p for p in (profile.get("name"), profile.get("headline")) if p)]
    if profile.get("location"):
        lines.append(f"Location: {profile['location']}")
    if profile.get("summary"):
        lines.append(f"About: {profile['summary']}")
    jobs = [
        ", ".join(p for p in (job.get("title"), job.get("company"), job.get("dates")) if p)
        for job in profile.get("work_experience") or []
    ]
    if jobs:
        lines.append("Experience:\n" + "\n".join(f"- {j}" for j in jobs if j))
    schools = [
        ", ".join(p for p in (e.get("degree"), e.get("school"), e.get("dates")) if p)
        for e in profile.get("education") or []
    ]
    if schools:
        lines.append("Education:\n" + "\n".join(f"- {s}" for s in schools if s))
    if profile.get("skills"):
        lines.append("Skills: " + ", ".join(profile["skills"]))
    return resume.normalize("\n".join(line for line in lines if line))


async def _set_source(session: AsyncSession, expert: Expert, **fields: Any) -> None:
    """Replaces the source. The same text again is a no-op. A new one clears
    what was built from the old one: before registered, about_you and the
    profile; from registered on, only the ideas (a bookable expert never
    loses their profile; they can regenerate it). Contract §6.4."""
    now = datetime.now(UTC)
    source = await session.get(ExpertSource, expert.id)
    if source is not None and source.text == fields["text"]:
        return
    if source is None:
        source = ExpertSource(expert_id=expert.id, **fields, extracted_at=now)
        session.add(source)
    else:
        for key, value in {"linkedin_url": None, "file_name": None, **fields}.items():
            setattr(source, key, value)
        source.extracted_at = now
    if expert.lifecycle == "onboarding":
        # A new CV (also on going Back): guess LinkedIn from it and search again.
        expert.onboarding = {k: v for k, v in state.without_search(expert.onboarding).items()
                             if k not in ("linkedin_guessed_at", "linkedin_candidates")} if expert.onboarding else None
        expert.about_you = None
        expert.profile = None
        expert.profile_inputs_hash = None
        expert.profile_generated_at = None
        expert.profile_edited_at = None
    elif expert.about_you:
        expert.about_you = {**expert.about_you, "ideas": []}
    expert.updated_at = now


@router.put("/source", response_model=ExpertOut)
async def set_linkedin_source(body: SourceIn, user: User = CurrentUser) -> ExpertOut:
    """Runs the existing LinkedIn connector (the same lookup Workspace uses)
    and keeps a snapshot of the text: disconnecting LinkedIn in Workspace
    later doesn't take it away. Also connects LinkedIn on the account, as
    Workspace would. An unchanged link reuses the stored lookup instead of
    a new, paid one."""
    url = _normalize_linkedin_url(body.linkedin_url)
    if url is None:
        fail(422, "validation", field="linkedin_url", reason="not a LinkedIn profile link")
    async with db_manager.session() as session:
        await _expert_of(session, user)   # 404 before paying for a lookup
        db_user = await signed_in_row(session, user)
        stored = db_user.linkedin_profile if db_user.linkedin_url == url else None

    if stored is None:
        try:
            found = await lookup_linkedin_profile(url, user_id=user.id)
        except Exception:  # noqa: BLE001 - provider/LLM failure: the client can retry
            logger.warning("linkedin lookup failed", exc_info=True, extra={"user_id": str(user.id)})
            fail(502, "provider_failed")
        if not found.found:
            fail(422, "linkedin_not_found")
        stored = found.model_dump(
            include={"name", "headline", "location", "work_experience", "education", "skills", "summary"}
        )
        async with db_manager.session() as session:
            db_user = await signed_in_row(session, user)
            db_user.set_linkedin(found.linkedin_url, found.source, found.raw_snippet, stored)

    text = _linkedin_text(stored)
    if not text:
        fail(422, "linkedin_not_found")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        await _set_source(session, expert, kind="linkedin", linkedin_url=url, text=text)
        return await _out(session, expert)


@router.post("/source/resume", response_model=ExpertOut)
async def set_resume_source(file: UploadFile, user: User = CurrentUser) -> ExpertOut:
    """A PDF or Word (.docx) résumé, at most 5 MB. The text is taken out here;
    the file is never stored and never sent anywhere."""
    data = await file.read(resume.MAX_UPLOAD_BYTES + 1)
    if len(data) > resume.MAX_UPLOAD_BYTES:
        fail(413, "file_too_large", max_bytes=resume.MAX_UPLOAD_BYTES)
    try:
        # Parsing is CPU work: off the event loop.
        _kind, text = await asyncio.to_thread(resume.extract_text, data)
    except resume.UnsupportedFile:
        fail(415, "unsupported_file", accepted=["pdf", "docx"])
    except resume.NoText:
        fail(422, "no_text", reason="no readable text: a scanned PDF? Upload a PDF with text, or a .docx")
    file_name = (file.filename or "resume")[-255:]
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        await _set_source(session, expert, kind="resume", file_name=file_name, text=text)
        return await _out(session, expert)


# --- AI steps (contract §6.5) --------------------------------------------------

async def _ai_allowed(session: AsyncSession, user: User) -> None:
    if await ai.calls_today(session, user.id) >= ai.AI_CALLS_PER_DAY:
        fail(429, "ai_budget", limit=ai.AI_CALLS_PER_DAY)


async def _source_of(session: AsyncSession, expert: Expert) -> ExpertSource:
    source = await session.get(ExpertSource, expert.id)
    if source is None:
        fail(409, "source_missing")
    return source


def _inputs_hash(source_text: str, about_you: dict[str, Any] | None) -> str:
    answer = (about_you or {}).get("answer", "")
    skipped = (about_you or {}).get("skipped", False)
    main = (about_you or {}).get("main_expertise") or []
    return hashlib.sha256(f"{source_text}\0{answer}\0{skipped}\0{'|'.join(main)}".encode()).hexdigest()


@router.post("/ai/ideas", response_model=ExpertOut)
async def generate_ideas(user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        source = await _source_of(session, expert)
        await _ai_allowed(session, user)
        first_name, text = expert.first_name, source.text
    # No transaction open during the model call.
    try:
        found = await ai.ideas(user.id, first_name, text)
    except ai.AiFailed:
        fail(502, "ai_failed")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        current = expert.about_you or {"answer": "", "input_mode": None, "skipped": False}
        expert.about_you = {**current, "ideas": found}
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.put("/about-you", response_model=ExpertOut)
async def set_about_you(body: AboutYouIn, user: User = CurrentUser) -> ExpertOut:
    if body.skipped and body.answer.strip():
        fail(422, "validation", field="answer", reason="must be empty when skipped")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        await _source_of(session, expert)
        current = expert.about_you or {}
        expert.about_you = {**current, "ideas": current.get("ideas", []), "answer": body.answer.strip(),
                            "input_mode": None if body.skipped else body.input_mode, "skipped": body.skipped}
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.put("/main-expertise", response_model=ExpertOut)
async def set_main_expertise(body: MainExpertiseIn, user: User = CurrentUser) -> ExpertOut:
    """The main expertise the expert named after skipping About you (D42 v2).
    Lives in about_you, so no migration; a new source still resets it.
    v2 no longer shows About you, so naming it without an answer marks About
    you as skipped (verification and the profile read it that way)."""
    if not get_settings().app.expert_onboarding_v2_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        current = expert.about_you or {}
        about = {"answer": "", "input_mode": None, "ideas": [], **current, "main_expertise": body.items}
        if not about.get("answer"):
            about["skipped"] = True
        expert.about_you = about
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.post("/ai/profile", response_model=ExpertOut)
async def generate_profile(user: User = CurrentUser) -> ExpertOut:
    """Idempotent: same source and answer as the last generation returns the
    stored profile without calling the model."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        if state.v3_on():
            # v3: the CV is optional - the profile is written from the CV and/or
            # the links the expert kept (v3.profile_text).
            from .v3 import profile_text  # noqa: PLC0415 - v3 imports this module
            existing = await session.get(ExpertSource, expert.id)
            source_text = profile_text(existing.text if existing else None, expert.onboarding)
            if not source_text:
                fail(409, "source_missing")
        else:
            source_text = (await _source_of(session, expert)).text
        inputs = _inputs_hash(source_text, expert.about_you)
        if expert.profile is not None and expert.profile_inputs_hash == inputs:
            return state.to_out(await state.load(session, expert))
        await _ai_allowed(session, user)
        market, text = expert.market, source_text
        name = " ".join(p for p in (expert.first_name, expert.last_name) if p)
        answer = None if (expert.about_you or {}).get("skipped") else (expert.about_you or {}).get("answer")
        main = ((expert.about_you or {}).get("main_expertise") or []
                if get_settings().app.expert_onboarding_v2_enabled else None)
    try:
        generated = await ai.profile(user.id, market, name, text, answer, main)
    except ai.AiFailed:
        fail(502, "ai_failed")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        now = datetime.now(UTC)
        expert.profile = generated
        expert.profile_inputs_hash = inputs
        expert.profile_generated_at = now
        expert.profile_edited_at = None
        expert.updated_at = now
        return await _out(session, expert)


async def _taxonomy_row(session: AsyncSession, proposal: dict[str, Any],
                        known: dict[str, TaxonomyExpertise]) -> TaxonomyExpertise | None:
    """The known expertise the AI picked, or the "new" one it named (created
    for our review the first time it shows up)."""
    if proposal.get("expertise") in known:
        return known[proposal["expertise"]]
    expertise_id, domain_id = slug(proposal.get("new_expertise", "")), slug(proposal.get("new_domain", ""))
    if not expertise_id or not domain_id:
        return None
    existing = await session.get(TaxonomyExpertise, expertise_id)
    if existing is not None:
        while existing.merged_into_id:   # a merged slug points at the kept one
            kept = await session.get(TaxonomyExpertise, existing.merged_into_id)
            if kept is None:
                break
            existing = kept
        return existing
    if await session.get(TaxonomyDomain, domain_id) is None:
        session.add(TaxonomyDomain(id=domain_id, name=domain_id.replace("_", " ").capitalize(), status="new"))
        await session.flush()
    row = TaxonomyExpertise(id=expertise_id, domain_id=domain_id, name=expertise_id.replace("_", " ").capitalize(),
                            status="new", recruiting=False)
    session.add(row)
    await session.flush()
    logger.info("new taxonomy expertise", extra={"expertise": expertise_id, "domain": domain_id})
    return row


@router.post("/ai/expertises", response_model=ExpertOut)
async def generate_expertises(user: User = CurrentUser) -> ExpertOut:
    """Names the expert's expertises with the taxonomy: known ones first, a
    new one only when nothing known fits. What the expert already confirmed
    or rejected keeps its status."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        if not expert.profile:
            fail(409, "wrong_lifecycle", lifecycle=expert.lifecycle, reason="no profile yet")
        await _ai_allowed(session, user)
        known = list((await session.execute(
            select(TaxonomyExpertise).where(TaxonomyExpertise.status == "known").order_by(TaxonomyExpertise.id)
        )).scalars().all())
        domains = list((await session.execute(
            select(TaxonomyDomain.id).where(TaxonomyDomain.status == "known").order_by(TaxonomyDomain.id)
        )).scalars().all())
        profile = dict(expert.profile)
    try:
        proposals = await ai.expertises(user.id, known, domains, profile)
    except ai.AiFailed:
        fail(502, "ai_failed")

    tags = set(profile.get("expertise", []))
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        by_id = {e.id: e for e in known}
        existing = {x.expertise_id: x for x in (await session.execute(
            select(ExpertExpertise).where(ExpertExpertise.expert_id == expert.id)
        )).scalars().all()}
        kept: set[str] = set()
        for rank, proposal in enumerate(proposals[:3], start=1):
            row = await _taxonomy_row(session, proposal, by_id)
            if row is None or row.id in kept:
                continue
            kept.add(row.id)
            title = str(proposal.get("title", "")).strip()[:60] or row.name
            covers = [c for c in proposal.get("covers", []) if c in tags]
            current = existing.get(row.id)
            if current is None:
                session.add(ExpertExpertise(expert_id=expert.id, expertise_id=row.id, title=title, covers=covers,
                                            status="proposed", rank=rank))
            else:
                current.title, current.covers, current.rank = title, covers, rank
        # Proposals the AI no longer makes go away; what the expert decided stays.
        for expertise_id, row_ in existing.items():
            if expertise_id not in kept and row_.status == "proposed":
                await session.delete(row_)
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.post("/expertises", response_model=ExpertOut)
async def add_own_expertise(body: OwnExpertiseIn, user: User = CurrentUser) -> ExpertOut:
    """An area the expert adds themselves (owner, 2026-12-18), kept as they wrote it and ticked.
    The same taxonomy call as the suggestions places it (a known expertise, else a new one for
    our review), so search and matching treat it like any other."""
    title = " ".join(body.title.split())
    async with db_manager.session() as session:
        await _expert_of(session, user)
        await _ai_allowed(session, user)
        known = list((await session.execute(
            select(TaxonomyExpertise).where(TaxonomyExpertise.status == "known").order_by(TaxonomyExpertise.id)
        )).scalars().all())
        domains = list((await session.execute(
            select(TaxonomyDomain.id).where(TaxonomyDomain.status == "known").order_by(TaxonomyDomain.id)
        )).scalars().all())
    try:
        proposals = await ai.expertises(user.id, known, domains, {
            "headline": title, "about": f"The expert offers guidance on: {title}", "expertise": [title]})
    except ai.AiFailed:
        fail(502, "ai_failed")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        by_id = {e.id: e for e in known}
        row = None
        for proposal in proposals:
            row = await _taxonomy_row(session, proposal, by_id)
            if row is not None:
                break
        if row is None:
            fail(422, "validation", field="title", reason="we couldn't place that - try other words")
        mine = list((await session.execute(
            select(ExpertExpertise).where(ExpertExpertise.expert_id == expert.id)
        )).scalars().all())
        current = next((x for x in mine if x.expertise_id == row.id), None)
        if current is None:
            session.add(ExpertExpertise(expert_id=expert.id, expertise_id=row.id, title=title, covers=[],
                                        status="confirmed", rank=max((x.rank for x in mine), default=0) + 1))
        else:
            current.title, current.status = title, "confirmed"
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.patch("/expertises/{expertise}", response_model=ExpertOut)
async def set_expertise_status(expertise: str, body: ExpertiseStatusIn, user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        row = (await session.execute(select(ExpertExpertise).where(
            ExpertExpertise.expert_id == expert.id, ExpertExpertise.expertise_id == expertise,
        ))).scalar_one_or_none()
        if row is None:
            fail(404, "no_expertise")
        row.status = body.status
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


@router.post("/ai/transcribe")
async def transcribe_voice(file: UploadFile, user: User = CurrentUser) -> dict[str, str]:
    """A voice note from "Tell us about you" → {"text"}. Needs the voice
    consent. The audio is sent to the provider and not kept; nothing is
    stored here either - the expert reviews the text and sends it with PUT
    about-you."""
    data = await file.read(ai.MAX_AUDIO_BYTES + 1)
    if len(data) > ai.MAX_AUDIO_BYTES:
        fail(413, "file_too_large", max_bytes=ai.MAX_AUDIO_BYTES)
    if not data:
        fail(422, "validation", field="file", reason="no recording received")
    async with db_manager.session() as session:
        expert = await _expert_of(session, user)
        if "voice" not in state.active_consents(await state.load(session, expert)):
            fail(422, "consent_required", kind="voice", current_version=rules.CURRENT_CONSENTS[expert.market]["voice"])
        await _ai_allowed(session, user)
    try:
        text = await ai.transcribe(user.id, data)
    except ai.UnsupportedAudio:
        fail(415, "unsupported_file", accepted=["webm", "mp4"])
    except TranscriptionUnavailable:
        fail(503, "transcription_unavailable")
    except ai.AiFailed:
        fail(502, "ai_failed")
    if not text:
        fail(422, "no_speech", reason="we didn't catch anything: try again, closer to the mic")
    return {"text": text[: ai.MAX_ANSWER_CHARS]}
