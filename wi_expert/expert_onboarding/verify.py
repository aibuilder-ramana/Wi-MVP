"""/api/me/expert: finishing the onboarding and getting verified (Wi Experts
API contract §6.6, §6.7, §6.10). Same flag and session as router.py.

    POST /api/me/expert/complete                              onboarding → registered
    POST /api/me/expert/identity-check                        real-person check (mock locally)
    PUT  /api/me/expert/expertises/{expertise}/credential     register + number, for our team to check
    POST /api/me/expert/expertises/{expertise}/credential/file  the certificate, only for offline registers

Nothing here decides who gets recommended: these record facts (real person
verified, credential verified or not) for the matching engine (decision log
D10). The ID photo is read and dropped, never stored or logged.
"""
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, Form, UploadFile
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common import credits
from wi_common.db.models import (
    Expert,
    ExpertCredential,
    ExpertCredentialFile,
    ExpertExpertise,
    ExpertIdentityCheck,
    ExpertPhoto,
    TaxonomyExpertise,
    User,
)
from wi_common.db.session import db_manager

from ..auth import CurrentUser
from ..config import get_settings
from ..expert_calendar import default_hours
from ..expert_chats import match_doc, starters
from . import default_prices, rules, slugs, state, verification
from .router import _expert_of, _out, fail, require_enabled
from .schemas import CredentialIn, ExpertOut

logger = logging.getLogger("wi_expert.expert_onboarding.verify")

router = APIRouter(prefix="/api/me/expert", tags=["expert-onboarding"], dependencies=[Depends(require_enabled)])


async def _write_page_and_match(expert_id: uuid.UUID) -> None:
    """After sign-up, in the background: the page's starter questions, then the match
    document, which reads them (owner, 2026-12-20)."""
    await starters.write_for(expert_id)
    await match_doc.write_for(expert_id)


@router.post("/complete", response_model=ExpertOut)
async def complete_onboarding(background: BackgroundTasks, user: User = CurrentUser) -> ExpertOut:
    """onboarding → registered once everything required is there. Idempotent
    once registered or later. Finishing also writes the public page's starter
    questions, once, in the background after the response (owner, 2026-12-19)."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        if expert.lifecycle != "onboarding":
            return await _registered(session, expert)
        bundle = await state.load(session, expert)
        now = datetime.now(UTC)
        if state.v3_on():
            # The sign-up canvas: done when every step is (state._next_action_v3).
            # Only the expertise the expert confirmed counts; what they left
            # unpicked is dropped. Default prices until the expert sets their own (default_prices).
            if state.next_action(bundle) != "complete":
                fail(422, "incomplete", missing=[state.next_action(bundle)])
            await session.execute(update(ExpertExpertise).where(
                ExpertExpertise.expert_id == expert.id, ExpertExpertise.status == "proposed",
            ).values(status="not_me", updated_at=now))
            expert.lifecycle, expert.registered_at, expert.silver_at, expert.updated_at = "silver", now, now, now
            await slugs.assign(session, expert)
            await default_prices.add_if_none(session, expert)
            await default_hours.add_if_none(session, expert)
            logger.info("expert signed up (v3)", extra={"expert_id": str(expert.id), "market": expert.market})
            background.add_task(_write_page_and_match, expert.id)
            return await _registered(session, expert)
        missing = verification.missing_to_complete(bundle)
        if missing:
            fail(422, "incomplete", missing=missing)
        if get_settings().app.expert_onboarding_v2_enabled:
            # D42: finishing the short onboarding verifies the expert and
            # confirms every proposed expertise, so it is bookable and
            # recommendable for all of them. Rejected ones stay rejected.
            await session.execute(update(ExpertExpertise).where(
                ExpertExpertise.expert_id == expert.id, ExpertExpertise.status == "proposed",
            ).values(status="confirmed", updated_at=now))
            expert.lifecycle, expert.registered_at, expert.silver_at, expert.updated_at = "silver", now, now, now
            await slugs.assign(session, expert)
            await default_prices.add_if_none(session, expert)
            await default_hours.add_if_none(session, expert)
            logger.info("expert registered and verified (v2)",
                        extra={"expert_id": str(expert.id), "market": expert.market})
            background.add_task(_write_page_and_match, expert.id)
            return await _registered(session, expert)
        expert.lifecycle, expert.registered_at, expert.updated_at = "registered", now, now
        await slugs.assign(session, expert)
        await default_prices.add_if_none(session, expert)
        await default_hours.add_if_none(session, expert)
        logger.info("expert registered", extra={"expert_id": str(expert.id), "market": expert.market})
        background.add_task(_write_page_and_match, expert.id)
        return await _registered(session, expert)


async def _registered(session: AsyncSession, expert: Expert) -> ExpertOut:
    if not expert.is_dummy and expert.lifecycle in {"registered", "silver", "gold"}:
        await credits.grant(session, expert.user_id, expert=True)
    return await _out(session, expert)


# --- Real-person check --------------------------------------------------------

def _identity_check_allowed(b: state.ExpertBundle, document: str) -> None:
    e = b.expert
    if e.lifecycle == "onboarding":
        fail(409, "wrong_lifecycle", lifecycle=e.lifecycle, reason="complete the onboarding first")
    consent = state.active_consents(b).get("id_check")
    current = rules.CURRENT_CONSENTS[e.market]["id_check"]
    if consent is None or consent.version != current:
        fail(422, "consent_required", kind="id_check", current_version=current)
    summary = state.identity_check(b)
    if e.verified_name is not None or summary.status == "verified":
        fail(409, "already_verified")
    if summary.status == "pending":
        fail(409, "check_in_progress")
    if summary.attempts_left <= 0:
        fail(429, "too_many_attempts")
    if document not in verification.ID_DOCUMENTS[e.market]:
        fail(422, "validation", field="document", accepted=list(verification.ID_DOCUMENTS[e.market]))


@router.post("/identity-check", response_model=ExpertOut)
async def start_identity_check(document: str = Form(...), file: UploadFile | None = None,
                               user: User = CurrentUser) -> ExpertOut:
    """multipart: `document` (IdDocument) + `file` (JPEG/PNG/HEIC, ≤ 10 MB).
    The method isn't chosen yet (contract §7.1): off it's a 503; locally,
    EXPERT_IDENTITY_MODE=mock decides from the file name, synchronously."""
    async with db_manager.session() as session:
        _identity_check_allowed(await state.load(session, await _expert_of(session, user)), document)
    if not get_settings().app.expert_identity_mock():
        fail(503, "identity_check_unavailable")
    if file is None:
        fail(422, "validation", field="file", reason="a photo of the document is required")
    data = await file.read(verification.MAX_ID_PHOTO_BYTES + 1)
    if len(data) > verification.MAX_ID_PHOTO_BYTES:
        fail(413, "file_too_large", max_bytes=verification.MAX_ID_PHOTO_BYTES)
    if verification.image_type(data) is None:
        fail(415, "unsupported_file", accepted=["jpeg", "png", "heic"])
    failure = verification.mock_identity_result(file.filename)
    del data   # never stored, never logged

    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        # Re-checked under the lock: two uploads at once count once.
        _identity_check_allowed(await state.load(session, expert), document)
        now = datetime.now(UTC)
        name = verification.full_name(expert.first_name, expert.last_name)
        session.add(ExpertIdentityCheck(
            expert_id=expert.id, method="mock", document_type=document, status="failed" if failure else "verified",
            failure=failure, matched_name=None if failure else name, created_at=now, completed_at=now,
        ))
        if failure is None:
            _mark_real_person(expert, name, now)
        expert.updated_at = now
        logger.info("identity check", extra={"expert_id": str(expert.id), "method": "mock",
                                             "result": failure or "verified"})
        return await _out(session, expert)


def _mark_real_person(expert: Expert, name: str, now: datetime) -> None:
    """The check passed: the name locks to what was matched and the expert
    becomes bookable (registered → silver). Never moves a lifecycle back."""
    expert.verified_name = name
    if expert.lifecycle == "registered":
        expert.lifecycle, expert.silver_at = "silver", now


# --- Credentials (checked by hand in v1, decision log D15) ---------------------

async def _confirmed_expertise(session: AsyncSession, expert: Expert,
                               expertise: str) -> tuple[ExpertExpertise, dict[str, object]]:
    """The expert's confirmed expertise and the rule for their market."""
    row = (await session.execute(
        select(ExpertExpertise, TaxonomyExpertise)
        .join(TaxonomyExpertise, TaxonomyExpertise.id == ExpertExpertise.expertise_id)
        .where(ExpertExpertise.expert_id == expert.id, ExpertExpertise.expertise_id == expertise)
    )).first()
    if row is None:
        fail(404, "no_expertise")
    mine, taxonomy = row
    if mine.status != "confirmed":
        fail(409, "expertise_not_confirmed")
    rule = (taxonomy.credential_rules or {}).get(expert.market)
    if not rule:
        reason = "unclassified" if taxonomy.status == "new" and taxonomy.credential_rules is None else "not_required"
        fail(409, "credential_not_required", credential=reason)
    return mine, rule


async def _current_credential(session: AsyncSession, mine: ExpertExpertise) -> ExpertCredential | None:
    return (await session.execute(
        select(ExpertCredential).where(ExpertCredential.expert_expertise_id == mine.id)
        .order_by(ExpertCredential.created_at.desc()).limit(1)
    )).scalar_one_or_none()


@router.put("/expertises/{expertise}/credential", response_model=ExpertOut)
async def submit_credential(expertise: str, body: CredentialIn, user: User = CurrentUser) -> ExpertOut:
    """The register and registration number. While pending, sending it again
    corrects it; after a rejection it starts a new check (the old row stays
    as the audit trail)."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        mine, _ = await _confirmed_expertise(session, expert, expertise)
        current = await _current_credential(session, mine)
        if current is not None and current.status == "verified":
            fail(409, "already_verified")
        if current is not None and current.status == "pending":
            current.register, current.registration_number = body.register_name, body.registration_number
            current.name_on_register = body.name_on_register
        else:
            session.add(ExpertCredential(
                expert_expertise_id=mine.id, register=body.register_name,
                registration_number=body.registration_number, name_on_register=body.name_on_register,
                status="pending", created_at=datetime.now(UTC),
            ))
        expert.updated_at = datetime.now(UTC)
        logger.info("credential submitted", extra={"expert_id": str(expert.id), "expertise": expertise})
        return await _out(session, expert)


@router.post("/expertises/{expertise}/credential/file", response_model=ExpertOut)
async def upload_certificate(expertise: str, file: UploadFile, user: User = CurrentUser) -> ExpertOut:
    """A photo or PDF of the certificate (≤ 5 MB), only where the register
    can't be looked up online. Replaces an earlier file; deleted once our
    team records the check."""
    data = await file.read(verification.MAX_CERTIFICATE_BYTES + 1)
    if len(data) > verification.MAX_CERTIFICATE_BYTES:
        fail(413, "file_too_large", max_bytes=verification.MAX_CERTIFICATE_BYTES)
    content_type = verification.certificate_type(data)
    if content_type is None:
        fail(415, "unsupported_file", accepted=["pdf", "jpeg", "png"])
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        mine, rule = await _confirmed_expertise(session, expert, expertise)
        if not rule.get("file_accepted"):
            fail(409, "file_not_needed", reason="this register is checked online")
        current = await _current_credential(session, mine)
        if current is None or current.status != "pending":
            fail(409, "no_pending_credential")
        stored = await session.get(ExpertCredentialFile, current.id)
        if stored is None:
            session.add(ExpertCredentialFile(credential_id=current.id, content_type=content_type, data=data,
                                             created_at=datetime.now(UTC)))
        else:
            stored.content_type, stored.data = content_type, data
        expert.updated_at = datetime.now(UTC)
        return await _out(session, expert)


# --- The page's photo ----------------------------------------------------------

MAX_PHOTO_BYTES = 5 * 1024 * 1024


def photo_type(data: bytes) -> str | None:
    """JPEG, PNG or WebP, from the first bytes (what browsers show)."""
    kind = verification.image_type(data)
    if kind in ("image/jpeg", "image/png"):
        return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("/photo", response_model=ExpertOut)
async def upload_photo(file: UploadFile, user: User = CurrentUser) -> ExpertOut:
    """The photo on the expert's page (owner, 2026-12-19). The browser sends it
    already cropped square and shrunk; ≤ 5 MB here all the same. Replaces the
    earlier one, including the Google picture."""
    data = await file.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        fail(413, "file_too_large", max_bytes=MAX_PHOTO_BYTES)
    content_type = photo_type(data)
    if content_type is None:
        fail(415, "unsupported_file", accepted=["jpeg", "png", "webp"])
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        now = datetime.now(UTC)
        stored = await session.get(ExpertPhoto, expert.id)
        if stored is None:
            session.add(ExpertPhoto(expert_id=expert.id, content_type=content_type, data=data, updated_at=now))
        else:
            stored.content_type, stored.data, stored.updated_at = content_type, data, now
        # The version makes browsers and the share card fetch the new one.
        expert.avatar_url = f"/api/public/experts/{expert.id}/photo?v={int(now.timestamp())}"
        expert.updated_at = now
        logger.info("expert photo uploaded", extra={"expert_id": str(expert.id), "bytes": len(data)})
        return await _out(session, expert)
