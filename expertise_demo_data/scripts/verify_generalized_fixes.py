import asyncio
import uuid

from wi_super_root.query import answer_query

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

CASES = [
    ("What has Zoe Patel emailed me about?", "BUG A - expect ONLY Career Coaching, Recruiting - no unrelated Patels/Zoes"),
    ("How many different people have emailed me about health and wellness, and who are a few of them?", "BUG B - expect close to 39, not 7"),
    ("How many meetings do I have related to travel?", "BUG C - expect close to 9"),
    ("What do I have going on related to Gardening - any emails or meetings?", "BUG D - expect BOTH senders AND event titles"),
    ("How much did I spend on HDFC Bank last week?", "BUG E - expect ~4747.83, not ~15122"),
]


async def main():
    for question, note in CASES:
        answer = await answer_query(USER_ID, question)
        print(f"Q: {question}\nNote: {note}\nA: {answer}\n")


asyncio.run(main())
