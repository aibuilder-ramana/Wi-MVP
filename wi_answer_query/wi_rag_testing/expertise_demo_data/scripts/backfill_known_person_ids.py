"""One-off backfill for ExpertisePerson.known_person_ids, run once against
the seeded dummy dataset (jj8951887@gmail.com's account) after the
20260926_0900 migration adds the column. Derives mutual-connection edges
from ExpertiseSourceObject.participant_person_ids co-occurrence: two
people who appear together on the same source object (an email thread, a
WhatsApp group, a meeting) are inferred to know each other. Real ingestion
should populate this incrementally going forward the same way it already
populates participant_person_ids - this script only exists because the
synthetic dataset predates the column.

Usage: python3 backfill_known_person_ids.py [user_id]
Defaults to the jj8951887@gmail.com account's user_id if omitted.
"""
import asyncio
import sys
from itertools import combinations

from sqlalchemy import select

from wi_data_access.models import ExpertisePerson, ExpertiseSourceObject
from wi_data_access.utils.database import db_manager

_DEFAULT_USER_ID = "1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74"


async def main(user_id: str) -> None:
    async with db_manager.session() as session:
        result = await session.execute(
            select(ExpertiseSourceObject.participant_person_ids).where(
                ExpertiseSourceObject.user_id == user_id,
            )
        )
        edges: dict[str, set[str]] = {}
        for (participants,) in result.all():
            if not participants or len(participants) < 2:
                continue
            for a, b in combinations(sorted(set(participants)), 2):
                edges.setdefault(a, set()).add(b)
                edges.setdefault(b, set()).add(a)

        result = await session.execute(
            select(ExpertisePerson).where(ExpertisePerson.user_id == user_id)
        )
        people = list(result.scalars())
        updated = 0
        for person in people:
            known = sorted(edges.get(person.id, set()))
            if known:
                person.known_person_ids = known
                updated += 1

        print(f"{len(people)} people scanned, {updated} given known_person_ids")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else _DEFAULT_USER_ID
    asyncio.run(main(target))
