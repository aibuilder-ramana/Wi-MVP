import asyncio
import uuid

from wi_super_root.query.structured import compute_topics_for_person

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    result = await compute_topics_for_person(USER_ID, "Zoe Patel", "email")
    print(result)


asyncio.run(main())
