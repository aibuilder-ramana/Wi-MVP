import asyncio
import uuid

from wi_ingestion.topics.extractor import extract_topics

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")

SAMPLES = [
    "Subject: Discussion: Recruiting\nFrom: Zoe Patel <zoe.patel.00838@example.com>\nTo: jj8951887@gmail.com\n\nQuick update from our earlier conversation: Zoe Patel helped our group evaluate Recruiting and spotted issues the rest of us missed Happy to send the details.",
    "Subject: Discussion: Career Coaching\nFrom: Zoe Patel <zoe.patel.00838@example.com>\nTo: jj8951887@gmail.com\n\nFollowing up with the notes I promised. put together a checklist for Career Coaching and scheduled the next decision meeting Let me know if an introduction would help.",
    "Subject: Hello there\nFrom: friend@example.com\nTo: jj8951887@gmail.com\n\nJust checking in, how are you?",
]


async def main():
    for content in SAMPLES:
        result = await extract_topics(USER_ID, content)
        print(content.split("\n")[0], "->", result)


asyncio.run(main())
