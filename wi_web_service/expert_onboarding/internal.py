"""Our team's side of the expert checks (X-Service-Token; contract §6.10).
Behind the same EXPERT_ONBOARDING_ENABLED flag as the expert's routes.

    GET  /internal/experts/credentials/pending                         the review queue, oldest first
    GET  /internal/experts/{id}/expertises/{expertise}/credential/file the certificate, while pending
    POST /internal/experts/{id}/expertises/{expertise}/credential      verified / rejected
    GET  /internal/taxonomy                                            every expertise, `new` first
    PUT  /internal/taxonomy/expertises/{expertise}                     the review (decision log D14)
    POST /internal/taxonomy/expertises/{expertise}/merge               fold a `new` slug into another

The service token is shared, so who checked comes in the body and is stored
with the result.
"""
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Expert,
    ExpertCredential,
    ExpertCredentialFile,
    ExpertExpertise,
    TaxonomyDomain,
    TaxonomyExpertise,
)
from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token

from . import state, verification
from .router import fail, require_enabled
from .schemas import (
    CredentialResultIn,
    CredentialReviewOut,
    ExpertOut,
    MergeIn,
    TaxonomyExpertiseIn,
    TaxonomyExpertiseOut,
)

logger = logging.getLogger("wi_web_service.expert_onboarding.internal")

router = APIRouter(tags=["expert-onboarding-internal"],
                   dependencies=[Depends(require_enabled), Depends(require_service_token)])


# --- Credentials ----------------------------------------------------------------

@router.get("/internal/experts/credentials/pending", response_model=list[CredentialReviewOut])
async def pending_credentials(limit: int = 100) -> list[CredentialReviewOut]:
    """What our team has to look up: the current credential of each confirmed
    expertise that is still pending."""
    limit = max(1, min(limit, 500))
    async with db_manager.session() as session:
        newest = (select(ExpertCredential.expert_expertise_id, func.max(ExpertCredential.created_at).label("at"))
                  .group_by(ExpertCredential.expert_expertise_id).subquery())
        rows = (await session.execute(
            select(ExpertCredential, ExpertExpertise, Expert, TaxonomyExpertise,
                   ExpertCredentialFile.credential_id)
            .join(newest, (newest.c.expert_expertise_id == ExpertCredential.expert_expertise_id)
                  & (newest.c.at == ExpertCredential.created_at))
            .join(ExpertExpertise, ExpertExpertise.id == ExpertCredential.expert_expertise_id)
            .join(Expert, Expert.id == ExpertExpertise.expert_id)
            .join(TaxonomyExpertise, TaxonomyExpertise.id == ExpertExpertise.expertise_id)
            .outerjoin(ExpertCredentialFile, ExpertCredentialFile.credential_id == ExpertCredential.id)
            .where(ExpertCredential.status == "pending", ExpertExpertise.status == "confirmed")
            .order_by(ExpertCredential.created_at)
            .limit(limit)
        )).all()
    return [
        CredentialReviewOut(
            expert_id=expert.id, expert_name=verification.full_name(expert.first_name, expert.last_name) or None,
            market=expert.market,  # type: ignore[arg-type]  # check constraint
            expertise=mine.expertise_id, title=mine.title, register_name=c.register,
            registration_number=c.registration_number, name_on_register=c.name_on_register,
            has_file=file_id is not None, submitted_at=c.created_at,
            rule=state.credential_rule(expert.market, taxonomy),
        )
        for c, mine, expert, taxonomy, file_id in rows
    ]


async def _credential_of(session: AsyncSession, expert_id: uuid.UUID, expertise: str,
                         *, lock: bool = False) -> tuple[Expert, ExpertCredential]:
    """The expert and the current credential of that expertise."""
    query = select(Expert).where(Expert.id == expert_id)
    expert = (await session.execute(query.with_for_update() if lock else query)).scalar_one_or_none()
    if expert is None:
        fail(404, "no_expert")
    current = (await session.execute(
        select(ExpertCredential)
        .join(ExpertExpertise, ExpertExpertise.id == ExpertCredential.expert_expertise_id)
        .where(ExpertExpertise.expert_id == expert_id, ExpertExpertise.expertise_id == expertise)
        .order_by(ExpertCredential.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    if current is None:
        fail(404, "no_credential")
    return expert, current


@router.get("/internal/experts/{expert_id}/expertises/{expertise}/credential/file")
async def certificate_file(expert_id: uuid.UUID, expertise: str) -> Response:
    async with db_manager.session() as session:
        _, current = await _credential_of(session, expert_id, expertise)
        stored = await session.get(ExpertCredentialFile, current.id)
        if stored is None:
            fail(404, "no_file")
        extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}.get(stored.content_type, "bin")
        return Response(content=stored.data, media_type=stored.content_type, headers={
            "Content-Disposition": f'attachment; filename="certificate-{expertise}.{extension}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        })


@router.post("/internal/experts/{expert_id}/expertises/{expertise}/credential", response_model=ExpertOut)
async def record_credential_check(expert_id: uuid.UUID, expertise: str, body: CredentialResultIn) -> ExpertOut:
    """Our team's result. The certificate file, if any, is deleted here: only
    the result, the note and where we checked stay (decision log D15)."""
    if body.result == "rejected" and not body.note:
        fail(422, "validation", field="note", reason="tell the expert why it was rejected")
    async with db_manager.session() as session:
        expert, current = await _credential_of(session, expert_id, expertise, lock=True)
        if current.status != "pending":
            fail(409, "not_pending", current=current.status)
        now = datetime.now(UTC)
        current.status, current.note, current.checked_by = body.result, body.note, body.checked_by
        current.checked_register_url, current.checked_at = body.checked_register_url, now
        current.recheck_at = now + timedelta(days=verification.RECHECK_AFTER_DAYS) if body.result == "verified" else None
        await session.execute(delete(ExpertCredentialFile).where(ExpertCredentialFile.credential_id == current.id))
        expert.updated_at = now
        logger.info("credential checked", extra={"expert_id": str(expert.id), "expertise": expertise,
                                                 "result": body.result})
        await session.flush()
        return state.to_out(await state.load(session, expert))


# --- Taxonomy ---------------------------------------------------------------------

async def _taxonomy_out(session: AsyncSession, rows: list[TaxonomyExpertise]) -> list[TaxonomyExpertiseOut]:
    counts: dict[str, int] = dict((await session.execute(
        select(ExpertExpertise.expertise_id, func.count())
        .where(ExpertExpertise.status != "not_me").group_by(ExpertExpertise.expertise_id)
    )).all())
    return [
        TaxonomyExpertiseOut(
            id=t.id, domain=t.domain_id, name=t.name, describe=t.describe,
            status=t.status,  # type: ignore[arg-type]  # check constraint
            recruiting=t.recruiting, credential_rules=t.credential_rules,
            merged_into=t.merged_into_id, experts=counts.get(t.id, 0),
        )
        for t in rows
    ]


@router.get("/internal/taxonomy", response_model=list[TaxonomyExpertiseOut])
async def list_taxonomy() -> list[TaxonomyExpertiseOut]:
    async with db_manager.session() as session:
        rows = list((await session.execute(
            select(TaxonomyExpertise).order_by((TaxonomyExpertise.status == "known"), TaxonomyExpertise.id)
        )).scalars().all())
        return await _taxonomy_out(session, rows)


def _apply_review(row: TaxonomyExpertise, body: TaxonomyExpertiseIn) -> None:
    for field in ("status", "name", "describe", "recruiting"):
        if field in body.model_fields_set:
            value = getattr(body, field)
            if value is None:
                fail(422, "validation", field=field, reason="can't be cleared")
            setattr(row, field, value)
    if "credential_rules" in body.model_fields_set:
        rules: dict[str, Any] | None = (
            {market: rule.model_dump() for market, rule in body.credential_rules.items()}
            if body.credential_rules else None
        )
        row.credential_rules = rules


@router.put("/internal/taxonomy/expertises/{expertise}", response_model=TaxonomyExpertiseOut)
async def review_expertise(expertise: str, body: TaxonomyExpertiseIn) -> TaxonomyExpertiseOut:
    """Keep, rename, move or set the credential rule of an expertise. The
    credential status every expert sees is derived from the rule, so setting
    it updates all of them at once. Accepting a `new` expertise also accepts
    its `new` domain."""
    async with db_manager.session() as session:
        row = (await session.execute(
            select(TaxonomyExpertise).where(TaxonomyExpertise.id == expertise).with_for_update()
        )).scalar_one_or_none()
        if row is None:
            fail(404, "no_expertise")
        if row.merged_into_id:
            fail(409, "merged", into=row.merged_into_id)
        if body.domain is not None:
            if await session.get(TaxonomyDomain, body.domain) is None:
                fail(404, "no_domain")
            row.domain_id = body.domain
        _apply_review(row, body)
        if row.status == "known":
            await session.execute(update(TaxonomyDomain).where(TaxonomyDomain.id == row.domain_id)
                                  .values(status="known", updated_at=datetime.now(UTC)))
        row.updated_at = datetime.now(UTC)
        logger.info("taxonomy reviewed", extra={"expertise": expertise, "status": row.status,
                                                "credential": row.credential_rules is not None})
        await session.flush()
        return (await _taxonomy_out(session, [row]))[0]


@router.post("/internal/taxonomy/expertises/{expertise}/merge", response_model=TaxonomyExpertiseOut)
async def merge_expertise(expertise: str, body: MergeIn) -> TaxonomyExpertiseOut:
    """Folds a `new` slug into another expertise: its experts move over (an
    expert who already has the kept one just loses the duplicate) and the AI
    maps the slug to the kept one from now on."""
    if body.into == expertise:
        fail(422, "validation", field="into", reason="can't merge into itself")
    async with db_manager.session() as session:
        rows = {t.id: t for t in (await session.execute(
            select(TaxonomyExpertise).where(TaxonomyExpertise.id.in_([expertise, body.into])).with_for_update()
        )).scalars().all()}
        source, kept = rows.get(expertise), rows.get(body.into)
        if source is None or kept is None:
            fail(404, "no_expertise")
        if source.status != "new":
            fail(409, "validation", reason="only a new expertise can be merged")
        if source.merged_into_id or kept.merged_into_id:
            fail(409, "merged")
        have_kept = select(ExpertExpertise.expert_id).where(ExpertExpertise.expertise_id == kept.id)
        await session.execute(delete(ExpertExpertise).where(
            ExpertExpertise.expertise_id == source.id, ExpertExpertise.expert_id.in_(have_kept),
        ))
        await session.execute(update(ExpertExpertise).where(ExpertExpertise.expertise_id == source.id)
                              .values(expertise_id=kept.id, updated_at=datetime.now(UTC)))
        await session.execute(update(TaxonomyExpertise).where(TaxonomyExpertise.merged_into_id == source.id)
                              .values(merged_into_id=kept.id))
        source.merged_into_id, source.updated_at = kept.id, datetime.now(UTC)
        logger.info("taxonomy merged", extra={"expertise": expertise, "into": kept.id})
        await session.flush()
        return (await _taxonomy_out(session, [kept]))[0]
