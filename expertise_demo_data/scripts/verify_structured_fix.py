"""Bounded (6-call, not the full 113-case suite) verification of the new
structured query path against the exact golden-dataset cases that were
previously confirmed failing - category-count fabrication/miscounting,
topic-intersection false-positive, and finance top-merchant/bank-
comparison errors.
"""
import asyncio
import uuid

from wi_super_root.query import answer_query

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

CASES = [
    ("category_count_travel", "How many different people have emailed me about travel, and who are a few of them?",
     "expected: count close to 42, no fabricated names"),
    ("multi_sender_childcare", "Who has emailed me about Childcare?",
     "expected: exactly Ava Walker, Chloe Hernandez, Kevin Adams, Lucia Kumar, Priya Hill, Ravi Desai (6) - previously fabricated 'Jennifer Thompson', said 7"),
    ("multi_sender_artificial_intelligence", "Who has emailed me about Artificial Intelligence?",
     "expected: exactly Alejandro Gonzalez, Carlos Davis, Carlos Zhang, Jordan Singh, Kevin Carter, Riya Evans (6) - previously fabricated 3 names, said 8"),
    ("topic_intersection_interior_design_travel", "Who has discussed both Interior Design and Travel with me?",
     "expected: only people who match BOTH topics - previously wrongly included Henry Martin (matched only one)"),
    ("finance_top_merchant_by_total", "Which merchant have I spent the most money at in total?",
     "expected: IRCTC (~12227.09) - previously said APOLLO PHARMACY"),
    ("finance_bank_comparison_last_week", "Did I spend more at HDFC Bank or ICICI Bank last week?",
     "expected: whichever is actually higher from real data - previously got the direction wrong"),
]


async def main():
    for case_id, question, note in CASES:
        answer = await answer_query(USER_ID, question)
        print(f"=== {case_id} ===")
        print(f"Q: {question}")
        print(f"Note: {note}")
        print(f"A: {answer}")
        print()


asyncio.run(main())
