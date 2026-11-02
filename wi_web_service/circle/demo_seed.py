"""TEMPORARY: fixes the existing "Wi Demo Roster (system)" people/topics/
scores (wi_answer_query/wi_rag_testing/expertise_demo_data/scripts/
seed_demo_roster.py) so the real Circle tab (wi_web_service/circle/)
actually renders them, and adds a second wave of new people/topics for
breadth. See serialize.py + constants.py for the exact fields read -
every field below is chosen to match those exactly, not just satisfy the
DB schema.

What was broken (confirmed live via main.py's temporary
/internal/circle-demo-diagnostic endpoint, 2026-11-02): every person's
`relationship` was `{}` - no `type`, so circle_for_person() puts every one
of them in "unsorted", none in family/friends/work/hood/community.
`expertise_kind="direct_experience"` is not one of the three values the UI
recognizes (durable/situational/mixed). `claim_ids` was never set on any
score row - zero ExpertiseClaim/ExpertiseSourceObject/ExpertiseClaimEvidence
rows exist at all, so every person-detail topic card has no claim sentence
and no evidence to show.

Lives here (not just as a standalone script) only because wi_web_service's
Docker image doesn't have wi_answer_query available to import from - this
is the one deployable copy. Triggered once via main.py's temporary
/internal/circle-demo-enrich endpoint; delete both once run against
production and confirmed.

Naturally idempotent: _write_claim_chain skips recreating a claim whose
deterministic id already exists, and person/relationship writes are
harmless to redo. Safe to re-run.
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from wi_data_access.models import (
    ExpertiseClaim, ExpertiseClaimEvidence, ExpertisePerson, ExpertisePersonTopicScore,
    ExpertiseSourceObject, ExpertiseTopic, User,
)
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import generate_unique_invite_code

_PREDICATE_FOR_KIND = {"durable": "has_expertise", "situational": "has_experience", "mixed": "recommended"}

# Matches seed_demo_roster.py's own (person_id, name, topic_id) exactly for
# the first 18 - this is a FIX of those same rows, not a duplicate of them -
# plus 8 net-new people/topics for breadth. Topic label/category are always
# included (even for the original 18, copied verbatim from
# seed_demo_roster.py's own TOPICS list) and _upsert_topic is always called,
# not just for the new ones - confirmed live (2026-11-02) that 2 of the
# original 18 topics are actually missing from the DB (diagnostic showed
# topics=16, persons=18), so skipping the upsert for "existing" entries
# 500'd on an expertise_claims_object_id_fkey violation the moment one of
# those two was hit.
# (person_id, name, topic_id, topic_label, topic_category,
#  relationship_type, expertise_kind, days_since_last_contact,
#  evidence_text, claim_status)
_PEOPLE = [
    ("per_demo_0001", "Priya Nair", "topic_childcare", "Childcare", "family",
     "family", "durable", 20,
     "I've been doing in-home childcare and nanny placements for 8 years now - happy to help you find someone trustworthy.",
     "active"),
    ("per_demo_0002", "Marcus Chen", "topic_home_repair", "Home Repair & Contractors", "home",
     "friend", "durable", 45,
     "I've done contracting work on the side for years, mostly kitchen and bathroom remodels.", "active"),
    ("per_demo_0003", "Sofia Alvarez", "topic_moving", "Moving & Relocation", "home",
     "colleague", "situational", 200,
     "We moved cross-country last year - I can share everything that went wrong so you don't repeat it.", "active"),
    ("per_demo_0004", "David Okafor", "topic_visa", "Visa & Immigration", "legal",
     "former_colleague", "situational", 60,
     "I went through the H-1B process myself a couple years back, still remember every step.", "active"),
    ("per_demo_0005", "Emily Novak", "topic_job_search", "Job Search & Interviewing", "career",
     "professional_contact", "situational", 15,
     "I interviewed at a dozen companies this year before landing my current role - happy to compare notes.", "active"),
    ("per_demo_0006", "Ravi Deshmukh", "topic_wedding", "Wedding Planning", "family",
     "neighbor", "situational", 30,
     "We just finished planning our own wedding, I have a whole spreadsheet of vendors.", "active"),
    ("per_demo_0007", "Hannah Kim", "topic_mortgage", "Mortgages & Home Buying", "finance",
     "community_contact", "durable", 10,
     "I work as a loan officer, mortgages are literally my day job.", "active"),
    ("per_demo_0008", "Jonas Weber", "topic_startup_legal", "Startup Legal & Incorporation", "legal",
     "family", "durable", 90,
     "I'm a startup lawyer, I've incorporated a few dozen companies at this point.", "disputed"),
    ("per_demo_0009", "Aisha Rahman", "topic_freelance_tax", "Freelance Taxes", "finance",
     "friend", "durable", 5,
     "I'm a CPA who specializes in freelancer and 1099 taxes.", "active"),
    ("per_demo_0010", "Liam O'Brien", "topic_school_admissions", "School Admissions", "family",
     "colleague", "situational", 220,
     "We just went through the whole school admissions process with our oldest.", "active"),
    ("per_demo_0011", "Grace Tan", "topic_fitness_coach", "Fitness Coaching", "health",
     "former_colleague", "durable", 18,
     "I'm a certified personal trainer, been coaching clients for 6 years.", "active"),
    ("per_demo_0012", "Noah Fischer", "topic_therapy", "Therapy & Mental Health Support", "health",
     "professional_contact", "durable", 40,
     "I'm a licensed therapist, happy to point you toward the right kind of support.", "disputed"),
    ("per_demo_0013", "Isabella Rossi", "topic_car_buying", "Buying a Car", "daily_life",
     "neighbor", "situational", 25,
     "I just went through the whole car-buying process last month, learned a lot the hard way.", "active"),
    ("per_demo_0014", "Ethan Park", "topic_pet_care", "Pet Care & Vets", "daily_life",
     "community_contact", "mixed", 12,
     "I'm a vet tech and I've also got two rescue dogs of my own.", "active"),
    ("per_demo_0015", "Camille Dubois", "topic_travel_planning", "Travel Planning", "travel",
     "family", "durable", 8,
     "I used to work as a travel agent, still plan most of my friends' trips.", "active"),
    ("per_demo_0016", "Arjun Mehta", "topic_cloud_infra", "Cloud Infrastructure", "technology",
     "friend", "durable", 3,
     "I'm a cloud architect, been running production infra on AWS and GCP for years.", "active"),
    ("per_demo_0017", "Zara Hussain", "topic_fundraising", "Startup Fundraising", "career",
     "colleague", "situational", 210,
     "I raised a seed round for my startup last year, happy to share what actually worked.", "disputed"),
    ("per_demo_0018", "Tom Bennett", "topic_renovation", "Home Renovation", "home",
     "former_colleague", "situational", 50,
     "I just finished a full kitchen renovation, have opinions on every contractor I used.", "active"),
    ("per_demo_0019", "Olivia Martinez", "topic_elder_care", "Elder Care", "family",
     "family", "situational", 35,
     "I helped coordinate care for my grandmother for the last two years of her life.", "active"),
    ("per_demo_0020", "Kenji Sato", "topic_marathon", "Running a Marathon", "health",
     "friend", "situational", 22,
     "I ran my first marathon this spring, trained for 5 months straight.", "active"),
    ("per_demo_0021", "Fatima Al-Sayed", "topic_public_speaking", "Public Speaking", "career",
     "professional_contact", "durable", 60,
     "I coach executives on public speaking and presentations professionally.", "active"),
    ("per_demo_0022", "Lucas Silva", "topic_stocks", "Investing & Stocks", "finance",
     "neighbor", "durable", 15,
     "I've been investing for over a decade and manage a small portfolio on the side.", "active"),
    ("per_demo_0023", "Mei Lin", "topic_language_learning", "Language Learning", "daily_life",
     "community_contact", "situational", 40,
     "I learned Spanish from scratch as an adult, happy to share what actually worked.", "active"),
    ("per_demo_0024", "Daniel Cohen", "topic_insurance_claims", "Home Insurance Claims", "home",
     "colleague", "durable", 190,
     "I work in insurance claims adjusting, home claims specifically.", "active"),
    ("per_demo_0025", "Chioma Eze", "topic_divorce_law", "Divorce & Family Law", "legal",
     "former_colleague", "durable", 70,
     "I'm a family law attorney, divorce cases are most of my practice.", "active"),
    ("per_demo_0026", "Ben Carter", "topic_home_repair", "Home Repair & Contractors", "home",
     "friend", "situational", 5,
     "I just redid my own deck and fence this summer, learned every mistake to avoid.", "active"),
]

# on_wi variety: these two existing people get a matching plain User row
# (no phone - never a real contactable account, same trick
# curate_circle_node_states.py already uses for the same purpose).
_ON_WI_EMAILS = {"per_demo_0001": "priya.nair.demo@example.com", "per_demo_0016": "arjun.mehta.demo@example.com"}


def _relationship_strength(days_ago: int) -> float:
    return round(max(0.35, min(0.95, 0.9 - days_ago / 400)), 2)


async def _upsert_topic(session, topic_id: str, label: str, category: str, user_id: uuid.UUID) -> None:
    if await session.get(ExpertiseTopic, topic_id) is None:
        session.add(ExpertiseTopic(id=topic_id, user_id=user_id, label=label, category=category))
        await session.flush()


async def _upsert_person(session, person_id: str, name: str, user_id: uuid.UUID, email: str | None) -> ExpertisePerson:
    person = await session.get(ExpertisePerson, person_id)
    if person is None:
        person = ExpertisePerson(id=person_id, user_id=user_id, name=name, email=email)
        session.add(person)
        await session.flush()
    elif email and not person.email:
        person.email = email
    return person


def _apply_relationship(person: ExpertisePerson, rel_type: str, days_ago: int, now: datetime) -> None:
    person.relationship = {
        "type": rel_type,
        "relationship_strength": _relationship_strength(days_ago),
        "reachability": 0.7,
        "last_interaction_at": (now - timedelta(days=days_ago)).isoformat(),
        "channels_used": ["whatsapp", "email"],
    }


async def _write_claim_chain(
    session, user_id: uuid.UUID, person_id: str, topic_id: str, kind: str,
    evidence_text: str, status: str, now: datetime,
) -> str:
    claim_id = f"claim_{person_id}_{topic_id}"
    if await session.get(ExpertiseClaim, claim_id) is not None:
        return claim_id  # already fixed in a prior run

    source_id = f"src_{person_id}_{topic_id}"
    evidence_id = f"ce_{person_id}_{topic_id}"

    session.add(ExpertiseSourceObject(
        id=source_id, user_id=user_id, source_type="conversation", object_type="message",
        content=evidence_text, synthetic=True, occurred_at=now,
    ))
    await session.flush()
    session.add(ExpertiseClaim(
        id=claim_id, user_id=user_id, subject_type="person", subject_id=person_id,
        predicate=_PREDICATE_FOR_KIND[kind], object_type="topic", object_id=topic_id,
        claim_role="direct", contribution_weight=1.0, confidence=0.85, observed_at=now,
        status=status, extractor_model="circle-demo-seed", extractor_version="1.0",
        prompt_version="circle-demo-v1",
    ))
    await session.flush()
    session.add(ExpertiseClaimEvidence(
        id=evidence_id, user_id=user_id, claim_id=claim_id, source_object_id=source_id,
        evidence_type="first_person_experience", evidence_strength=0.8,
        evidence_strength_label="strong",
        evidence_span={"start": 0, "end": len(evidence_text), "text": evidence_text},
    ))
    return claim_id


async def _upsert_score(session, user_id: uuid.UUID, person_id: str, topic_id: str, kind: str, claim_id: str, now: datetime) -> None:
    score_id = f"score_{person_id}_{topic_id}"
    score = await session.get(ExpertisePersonTopicScore, score_id)
    if score is None:
        session.add(ExpertisePersonTopicScore(
            id=score_id, user_id=user_id, person_id=person_id, topic_id=topic_id,
            expertise_kind=kind, claim_ids=[claim_id], expertise_score=0.8, confidence=0.85,
            direct_evidence_score=0.8, peer_evidence_score=0.0, public_evidence_score=0.0,
            source_diversity_score=0.3, recency_score=0.9, evidence_count=1,
            first_seen_at=now, last_seen_at=now,
        ))
    else:
        score.expertise_kind = kind
        score.claim_ids = [claim_id]
        if not score.evidence_count:
            score.evidence_count = 1


async def _apply_one(session, user_id, pid, name, tid, label, category, rel, kind, days_ago, text, status, now):
    # Always upserted, even for the 18 "existing" people - _upsert_topic is
    # a no-op if the topic's already there (see its own docstring for why
    # this matters: 2 of the 18 were silently missing).
    await _upsert_topic(session, tid, label, category, user_id)
    person = await _upsert_person(session, pid, name, user_id, _ON_WI_EMAILS.get(pid))
    _apply_relationship(person, rel, days_ago, now)
    claim_id = await _write_claim_chain(session, user_id, pid, tid, kind, text, status, now)
    await _upsert_score(session, user_id, pid, tid, kind, claim_id, now)


async def enrich(user_id: uuid.UUID) -> dict:
    now = datetime.now(timezone.utc)
    async with db_manager.session() as session:
        for pid, name, tid, label, category, rel, kind, days_ago, text, status in _PEOPLE:
            await _apply_one(session, user_id, pid, name, tid, label, category, rel, kind, days_ago, text, status, now)
        for pid, email in _ON_WI_EMAILS.items():
            existing_user = (await session.execute(select(User).where(User.email == email))).scalars().first()
            if existing_user is None:
                invite_code = await generate_unique_invite_code(session)
                session.add(User(name=pid, email=email, invite_code=invite_code))

    return {"people": len(_PEOPLE)}
