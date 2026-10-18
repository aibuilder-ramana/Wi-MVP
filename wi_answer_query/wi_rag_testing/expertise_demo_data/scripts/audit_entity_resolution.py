"""Entity-resolution audit: does the same real person (same email address,
by construction of our synthetic data - one email = one real identity)
ever end up as more than one distinct Person node in the graph? That
would be a genuine entity-resolution failure (undercounting is possible
in the OTHER direction too: two different real people wrongly merged
into one node) - checked here via the unambiguous "same email, different
node" signal, not name-similarity guessing.
"""
import asyncio
import uuid
from collections import defaultdict

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p)
        RETURN p.uuid AS uuid, p.name AS name, p.email AS email
        """,
        group_id=group_id,
    )
    print(f"Total Person nodes: {len(records)}")

    by_email = defaultdict(list)
    for r in records:
        if r["email"]:
            by_email[r["email"]].append((r["uuid"], r["name"]))

    split_identities = {email: nodes for email, nodes in by_email.items() if len(nodes) > 1}
    print(f"\nPerson nodes WITH an email set: {sum(len(v) for v in by_email.values())}")
    print(f"Distinct emails: {len(by_email)}")
    print(f"Emails split across >1 node (entity-resolution FAILURE): {len(split_identities)}")
    for email, nodes in list(split_identities.items())[:15]:
        print(f"  {email}: {nodes}")

    by_name = defaultdict(list)
    for r in records:
        by_name[r["name"]].append((r["uuid"], r["email"]))
    same_name_diff_uuid = {name: nodes for name, nodes in by_name.items() if len(nodes) > 1}
    print(f"\nNames shared by >1 distinct Person node (could be real coincidence OR a merge failure "
          f"in the other direction - inspect manually): {len(same_name_diff_uuid)}")
    for name, nodes in list(same_name_diff_uuid.items())[:15]:
        print(f"  {name!r}: {nodes}")

    no_email_count = sum(1 for r in records if not r["email"])
    print(f"\nPerson nodes with NO email set at all: {no_email_count} "
          f"(these can't be checked by this method - a name-only duplicate "
          f"among these would be invisible to this audit)")

    await gs.close()


asyncio.run(main())
