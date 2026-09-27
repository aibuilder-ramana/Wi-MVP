"""Final bounded re-verification across every fix made this session:
structured people-counting, source-type filtering, terse finance
phrasing, and topic-category normalization. Not the full 113-case
suite - a fixed, cost-conscious set covering each distinct fix.
"""
import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_super_root.query import answer_query

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

CASES = [
    ("Who has emailed me about Childcare?", "expect exactly 6: Ava Walker, Chloe Hernandez, Kevin Adams, Lucia Kumar, Priya Hill, Ravi Desai"),
    ("How many different people have emailed me about travel, and who are a few of them?", "expect count close to 42, real names only"),
    ("Which merchant have I spent the most money at in total?", "expect IRCTC"),
    ("Zomato spends for past 1 month", "expect ~3638.83"),
    ("How many people have I discussed Childcare with, including meetings?", "expect a HIGHER count than email-only (now correctly includes calendar attendees like Jennifer Thompson)"),
]


async def check_categories():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) "
        "RETURN t.name AS name, t.category AS category ORDER BY t.name",
        group_id=group_id,
    )
    print("=== Topic category normalization (direct DB check, zero LLM cost) ===")
    for r in records:
        print(f"  {r['name']!r} -> {r['category']!r}")
    await gs.close()
    print()


async def main():
    await check_categories()
    for question, note in CASES:
        answer = await answer_query(USER_ID, question)
        print(f"Q: {question}\nNote: {note}\nA: {answer}\n")


asyncio.run(main())
