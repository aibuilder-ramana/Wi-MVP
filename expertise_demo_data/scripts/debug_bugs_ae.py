import asyncio
import uuid

from wi_super_root.query.helpers import classify_structured_intent
from wi_super_root.query.structured import compute_finance_result, compute_topics_for_person

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    print("=== classify: Zoe Patel ===")
    plan_a = await classify_structured_intent(USER_ID, "What has Zoe Patel emailed me about?")
    print(plan_a)
    if plan_a and plan_a.get("person_name"):
        result_a = await compute_topics_for_person(USER_ID, plan_a["person_name"], plan_a.get("source", "any"))
        print(result_a)

    print("\n=== classify: HDFC last week ===")
    plan_e = await classify_structured_intent(USER_ID, "How much did I spend on HDFC Bank last week?")
    print(plan_e)
    if plan_e:
        from datetime import datetime, timedelta, timezone
        since = datetime.now(timezone.utc) - timedelta(days=7)
        result_e = await compute_finance_result(USER_ID, plan_e, since, None)
        print(result_e)


asyncio.run(main())
