import asyncio
import uuid

from wi_super_root.query import answer_query

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

QUESTIONS = [
    "Who has emailed me about Childcare?",
    "Who has emailed me about Artificial Intelligence?",
    "Zomato spends for past 1 month",
]


async def main():
    for q in QUESTIONS:
        answer = await answer_query(USER_ID, q)
        print(f"Q: {q}\nA: {answer}\n")


asyncio.run(main())
