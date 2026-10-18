"""Targeted cleanup for the calendar-organizer-email-leak bug (see
wi_ingestion/processors/calendar.py's fix): any Person node whose
"email" field equals the account owner's OWN email, but whose name isn't
literally that email string, has a provably wrong email (a real person
cannot share the account owner's personal email address) - traced to two
concrete real examples ("Jack Evans", "Robert Zhang") before running this
broader, general cleanup, not limited to those two.

Only clears the bad `email` property - never deletes the Person node
itself, since the node's other mentions/edges (e.g. "Jack Evans discussed
Europe Travel") are correct data, only the email attribution was wrong.
"""
import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
OWN_EMAIL = "jj8951887@gmail.com"


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    before, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p)
          AND p.email = $own_email AND p.name <> $own_email
        RETURN p.uuid AS uuid, p.name AS name
        """,
        group_id=group_id, own_email=OWN_EMAIL,
    )
    print(f"Found {len(before)} Person node(s) with wrongly-attributed self-email:")
    for r in before:
        print(f"  {r['name']} ({r['uuid']})")

    if before:
        await gs._graphiti.driver.execute_query(
            """
            MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p)
              AND p.email = $own_email AND p.name <> $own_email
            SET p.email = null
            """,
            group_id=group_id, own_email=OWN_EMAIL,
        )
        print(f"\nCleared the wrong email property on {len(before)} node(s).")

    await gs.close()


asyncio.run(main())
