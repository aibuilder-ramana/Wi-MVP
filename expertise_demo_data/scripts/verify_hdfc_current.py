import asyncio

from wi_super_root.query.helpers import extract_date_range


async def main():
    dr = await extract_date_range("How much did I spend on HDFC Bank last week?")
    print("current 'last week' resolves to:", dr)


asyncio.run(main())
