"""Zero-LLM-cost check: does the real ingested graph actually have queryable
structured properties (Topic.category, Transaction.amount/transaction_type)
that a Cypher aggregation could use directly, instead of delegating
counting/summing to an LLM reading a text fact-list? Answers the question
of whether a structured-query fix is even feasible against what's really
in the graph, before proposing to build it.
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

    print("=== Topic nodes: do they have a real 'category' property? ===")
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) "
        "RETURN t.name AS name, t.category AS category LIMIT 15",
        group_id=group_id,
    )
    for r in records:
        print(f"  {r['name']!r} -> category={r['category']!r}")

    print("\n=== Count distinct people linked to Topic(category='travel') via any edge ===")
    records2, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (p:Entity {group_id: $group_id})-[e:RELATES_TO]->(t:Entity {group_id: $group_id}) "
        "WHERE 'Person' IN labels(p) AND 'Topic' IN labels(t) AND t.category = 'travel' "
        "AND e.invalid_at IS NULL "
        "RETURN count(DISTINCT p) AS distinct_people, collect(DISTINCT p.name)[0..8] AS sample",
        group_id=group_id,
    )
    for r in records2:
        print(f"  distinct_people={r['distinct_people']}, sample={r['sample']}")

    print("\n=== Transaction nodes: do they have real 'amount'/'transaction_type' properties? ===")
    records3, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Transaction' IN labels(t) "
        "RETURN t.name AS name, t.amount AS amount, t.currency AS currency, "
        "t.transaction_type AS ttype LIMIT 10",
        group_id=group_id,
    )
    for r in records3:
        print(f"  {r['name']!r} amount={r['amount']!r} currency={r['currency']!r} type={r['ttype']!r}")

    await gs.close()


asyncio.run(main())
