"""Merges graph nodes that are unambiguous duplicates of each other -
the opposite direction from the dedup_patch fix (which stops two
DIFFERENT people from being wrongly merged). This only merges when the
identifier is truly unambiguous:
  - Person nodes: same group_id AND same non-null email (a real person
    has one email address - never merges by name alone, since a shared
    name is exactly the unsafe signal dedup_patch exists to distrust).
  - Topic nodes: same group_id AND same exact name (a topic's identity
    IS its name - "Apache Kafka" mentioned in 4 separate episodes should
    always be one node, there's no analogous "two different topics
    happen to share a name" risk the way there is for people).

For each duplicate group: picks the oldest node as canonical, redirects
every RELATES_TO edge (incoming and outgoing) and every episode MENTIONS
edge from every other node onto the canonical one, concatenates
non-duplicate summary text, then deletes the emptied duplicate nodes.

Supports --dry-run (default) to print exactly what would change without
touching anything - run with --apply to actually perform the merge.
"""
import asyncio
import sys
import uuid
from collections import defaultdict

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def _merge_group(gs, group_id: str, uuids: list, apply: bool) -> None:
    canonical, *duplicates = uuids  # oldest first (caller sorts by created_at)
    print(f"    canonical: {canonical}")
    for dup in duplicates:
        print(f"    merging duplicate: {dup}")
        if not apply:
            continue

        # Redirect outgoing RELATES_TO edges (dup)-[r]->(target)
        await gs._graphiti.driver.execute_query(
            """
            MATCH (dup:Entity {group_id: $group_id, uuid: $dup})-[r:RELATES_TO]->(target:Entity)
            WHERE target.uuid <> $canonical
            MATCH (canonical:Entity {group_id: $group_id, uuid: $canonical})
            CREATE (canonical)-[r2:RELATES_TO]->(target)
            SET r2 = properties(r)
            WITH r
            DELETE r
            """,
            group_id=group_id, dup=dup, canonical=canonical,
        )
        # Redirect incoming RELATES_TO edges (source)-[r]->(dup)
        await gs._graphiti.driver.execute_query(
            """
            MATCH (source:Entity)-[r:RELATES_TO]->(dup:Entity {group_id: $group_id, uuid: $dup})
            WHERE source.uuid <> $canonical
            MATCH (canonical:Entity {group_id: $group_id, uuid: $canonical})
            CREATE (source)-[r2:RELATES_TO]->(canonical)
            SET r2 = properties(r)
            WITH r
            DELETE r
            """,
            group_id=group_id, dup=dup, canonical=canonical,
        )
        # Redirect episode MENTIONS edges (ep)-[m]->(dup)
        await gs._graphiti.driver.execute_query(
            """
            MATCH (ep:Episodic)-[m:MENTIONS]->(dup:Entity {group_id: $group_id, uuid: $dup})
            MATCH (canonical:Entity {group_id: $group_id, uuid: $canonical})
            WHERE NOT EXISTS { MATCH (ep)-[:MENTIONS]->(canonical) }
            CREATE (ep)-[:MENTIONS]->(canonical)
            WITH m
            DELETE m
            """,
            group_id=group_id, dup=dup, canonical=canonical,
        )
        # Merge summary text, then delete the now-edgeless duplicate.
        await gs._graphiti.driver.execute_query(
            """
            MATCH (dup:Entity {group_id: $group_id, uuid: $dup})
            MATCH (canonical:Entity {group_id: $group_id, uuid: $canonical})
            WITH dup, canonical,
                 CASE WHEN dup.summary IS NOT NULL AND dup.summary <> canonical.summary
                      THEN coalesce(canonical.summary, '') + ' ' + dup.summary
                      ELSE canonical.summary END AS merged_summary
            SET canonical.summary = merged_summary
            DETACH DELETE dup
            """,
            group_id=group_id, dup=dup, canonical=canonical,
        )


async def main():
    apply = "--apply" in sys.argv
    print(f"Mode: {'APPLY (will modify the graph)' if apply else 'DRY RUN (no changes)'}\n")

    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    # --- Person nodes duplicated by identical, non-null email ---
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p) AND p.email IS NOT NULL "
        "RETURN p.uuid AS uuid, p.email AS email, p.created_at AS created_at ORDER BY p.created_at",
        group_id=group_id,
    )
    by_email = defaultdict(list)
    for r in records:
        by_email[r["email"]].append(r["uuid"])
    person_groups = {email: uuids for email, uuids in by_email.items() if len(uuids) > 1}

    print(f"=== Person duplicate groups (same email): {len(person_groups)} ===")
    for email, uuids in person_groups.items():
        print(f"  {email}: {len(uuids)} nodes")
        await _merge_group(gs, group_id, uuids, apply)

    # --- Topic nodes duplicated by identical name ---
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) "
        "RETURN t.uuid AS uuid, t.name AS name, t.created_at AS created_at ORDER BY t.created_at",
        group_id=group_id,
    )
    by_name = defaultdict(list)
    for r in records:
        by_name[r["name"]].append(r["uuid"])
    topic_groups = {name: uuids for name, uuids in by_name.items() if len(uuids) > 1}

    print(f"\n=== Topic duplicate groups (same name): {len(topic_groups)} ===")
    for name, uuids in topic_groups.items():
        print(f"  {name!r}: {len(uuids)} nodes")
        await _merge_group(gs, group_id, uuids, apply)

    await gs.close()
    print(f"\n{'Applied' if apply else 'Dry run complete - no changes made'}.")


asyncio.run(main())
