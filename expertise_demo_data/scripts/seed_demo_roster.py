"""One-time setup for the demo account's "improvised" recommendation flow
(see demo/wi_super_root_demo/expertise/demo_mock.py) - creates ONE dedicated, real
User row to own a small, fixed roster of ExpertisePerson/ExpertiseTopic/
ExpertisePersonTopicScore rows. This user is never a real Wi user (no
phone/email anyone can reach), it exists purely as the FK owner
config.DemoConfig.roster_user_id points at.

Idempotent by name: re-running finds the existing roster user (matched by
this script's own reserved name) instead of creating a duplicate.

Usage: python3 seed_demo_roster.py
Prints the roster user's id at the end - set that as DEMO_ROSTER_USER_ID.
"""
import asyncio

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_data_access.models import ExpertisePerson, ExpertisePersonTopicScore, ExpertiseTopic, User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import generate_unique_invite_code

ROSTER_OWNER_NAME = "Wi Demo Roster (system)"

# (topic_id, label, category)
TOPICS = [
    ("topic_childcare", "Childcare", "family"),
    ("topic_home_repair", "Home Repair & Contractors", "home"),
    ("topic_moving", "Moving & Relocation", "home"),
    ("topic_visa", "Visa & Immigration", "legal"),
    ("topic_job_search", "Job Search & Interviewing", "career"),
    ("topic_wedding", "Wedding Planning", "family"),
    ("topic_mortgage", "Mortgages & Home Buying", "finance"),
    ("topic_startup_legal", "Startup Legal & Incorporation", "legal"),
    ("topic_freelance_tax", "Freelance Taxes", "finance"),
    ("topic_school_admissions", "School Admissions", "family"),
    ("topic_fitness_coach", "Fitness Coaching", "health"),
    ("topic_therapy", "Therapy & Mental Health Support", "health"),
    ("topic_car_buying", "Buying a Car", "daily_life"),
    ("topic_pet_care", "Pet Care & Vets", "daily_life"),
    ("topic_travel_planning", "Travel Planning", "travel"),
    ("topic_cloud_infra", "Cloud Infrastructure", "technology"),
    ("topic_fundraising", "Startup Fundraising", "career"),
    ("topic_renovation", "Home Renovation", "home"),
]

# (person_id, name, topic_id, score)
PEOPLE = [
    ("per_demo_0001", "Priya Nair", "topic_childcare", 0.9),
    ("per_demo_0002", "Marcus Chen", "topic_home_repair", 0.85),
    ("per_demo_0003", "Sofia Alvarez", "topic_moving", 0.8),
    ("per_demo_0004", "David Okafor", "topic_visa", 0.92),
    ("per_demo_0005", "Emily Novak", "topic_job_search", 0.88),
    ("per_demo_0006", "Ravi Deshmukh", "topic_wedding", 0.75),
    ("per_demo_0007", "Hannah Kim", "topic_mortgage", 0.9),
    ("per_demo_0008", "Jonas Weber", "topic_startup_legal", 0.87),
    ("per_demo_0009", "Aisha Rahman", "topic_freelance_tax", 0.82),
    ("per_demo_0010", "Liam O'Brien", "topic_school_admissions", 0.78),
    ("per_demo_0011", "Grace Tan", "topic_fitness_coach", 0.86),
    ("per_demo_0012", "Noah Fischer", "topic_therapy", 0.84),
    ("per_demo_0013", "Isabella Rossi", "topic_car_buying", 0.7),
    ("per_demo_0014", "Ethan Park", "topic_pet_care", 0.76),
    ("per_demo_0015", "Camille Dubois", "topic_travel_planning", 0.89),
    ("per_demo_0016", "Arjun Mehta", "topic_cloud_infra", 0.93),
    ("per_demo_0017", "Zara Hussain", "topic_fundraising", 0.91),
    ("per_demo_0018", "Tom Bennett", "topic_renovation", 0.8),
]


async def main():
    async with db_manager.session() as session:
        owner = (await session.execute(
            select(User).where(User.name == ROSTER_OWNER_NAME)
        )).scalars().first()
        if owner is None:
            invite_code = await generate_unique_invite_code(session)
            owner = User(name=ROSTER_OWNER_NAME, invite_code=invite_code)
            session.add(owner)
            await session.flush()
        owner_id = owner.id

        for topic_id, label, category in TOPICS:
            stmt = pg_insert(ExpertiseTopic).values(
                id=topic_id, user_id=owner_id, label=label, category=category,
            ).on_conflict_do_nothing(index_elements=["id"])
            await session.execute(stmt)

        for person_id, name, topic_id, score in PEOPLE:
            stmt = pg_insert(ExpertisePerson).values(
                id=person_id, user_id=owner_id, name=name,
            ).on_conflict_do_nothing(index_elements=["id"])
            await session.execute(stmt)

            score_id = f"score_{person_id}_{topic_id}"
            stmt = pg_insert(ExpertisePersonTopicScore).values(
                id=score_id, user_id=owner_id, person_id=person_id, topic_id=topic_id,
                expertise_kind="direct_experience", expertise_score=score, confidence=score,
                direct_evidence_score=score, peer_evidence_score=0.0, public_evidence_score=0.0,
                source_diversity_score=1.0, recency_score=1.0, evidence_count=1,
            ).on_conflict_do_nothing(index_elements=["id"])
            await session.execute(stmt)

    print(f"Roster owner user_id: {owner_id}")
    print(f"Set this as DEMO_ROSTER_USER_ID in wi-super-root's environment.")


asyncio.run(main())
