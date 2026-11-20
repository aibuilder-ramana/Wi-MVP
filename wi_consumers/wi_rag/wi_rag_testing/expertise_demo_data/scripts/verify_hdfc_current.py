import asyncio

from wi_rag.answer.helpers import extract_date_range


async def main():
    dr = await extract_date_range("How much did I spend on HDFC Bank last week?", user_id=None)
    print("current 'last week' resolves to:", dr)


asyncio.run(main())
