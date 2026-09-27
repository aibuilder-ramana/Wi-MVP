"""Zero-LLM-cost check: what DID get extracted for a known financial
episode, if not a Transaction node? Traces the real edges/facts around
the IRCTC/Rs.3120 payment to see where the money data actually landed.
"""
import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    print("=== Edges (facts) whose text mentions IRCTC or 3120 ===")
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (a:Entity {group_id: $group_id})-[e:RELATES_TO {group_id: $group_id}]->(b:Entity {group_id: $group_id}) "
        "WHERE toLower(e.fact) CONTAINS 'irctc' OR e.fact CONTAINS '3120' "
        "RETURN labels(a) AS src_labels, a.name AS src_name, e.name AS edge_name, "
        "e.fact AS fact, labels(b) AS dst_labels, b.name AS dst_name LIMIT 15",
        group_id=group_id,
    )
    for r in records:
        print(f"  ({r['src_labels']} {r['src_name']!r}) -[{r['edge_name']}]-> ({r['dst_labels']} {r['dst_name']!r})")
        print(f"    fact: {r['fact']}")

    print("\n=== All distinct RELATES_TO edge names (edge 'name' property) in the graph ===")
    records2, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (:Entity {group_id: $group_id})-[e:RELATES_TO {group_id: $group_id}]->(:Entity {group_id: $group_id}) "
        "RETURN e.name AS edge_name, count(*) AS c ORDER BY c DESC",
        group_id=group_id,
    )
    for r in records2:
        print(f"  {r['edge_name']}: {r['c']}")

    await gs.close()


asyncio.run(main())
