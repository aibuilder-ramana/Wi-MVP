"""Cold storage for content that doesn't need to live in Postgres.

Today this holds exactly one thing: IngestionDocument's normalized text
(the input handed to Graphiti's add_episode). Postgres keeps only
operational data - checkpoints, tokens, hashes, timestamps - never the
content itself; see persistence.py for the one write path and
sync/runner.py for why content is never re-read at query time (search
reads Neo4j directly, never Postgres or S3 - this is purely a write-once,
rarely-read archive for re-processing).
"""
import asyncio
from functools import lru_cache

import boto3
from botocore.exceptions import ClientError

from ..config import get_settings

_CONTENT_PREFIX = "ingestion-documents"


class ColdStorage:
    """A thin, synchronous boto3 wrapper - calls run in a thread via
    asyncio.to_thread so they don't block the event loop, the same
    pattern used for Google API calls in wi_ingestion/connectors/retry.py.
    """

    def __init__(self):
        settings = get_settings().s3
        self._bucket = settings.bucket
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.endpoint_url,
            aws_access_key_id=settings.access_key,
            aws_secret_access_key=settings.secret_key,
            region_name=settings.region,
        )
        self._ensured_bucket = False

    def _ensure_bucket_sync(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)

    async def _ensure_bucket(self) -> None:
        if not self._ensured_bucket:
            await asyncio.to_thread(self._ensure_bucket_sync)
            self._ensured_bucket = True

    def _content_key(self, document_id) -> str:
        return f"{_CONTENT_PREFIX}/{document_id}.txt"

    async def put_ingestion_document_content(self, document_id, content: str) -> str:
        """Uploads content, returns the key to store as content_location."""
        await self._ensure_bucket()
        key = self._content_key(document_id)
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=content.encode("utf-8"),
            ContentType="text/plain; charset=utf-8",
        )
        return key

    async def get_text(self, key: str) -> str:
        await self._ensure_bucket()
        response = await asyncio.to_thread(self._client.get_object, Bucket=self._bucket, Key=key)
        body = await asyncio.to_thread(response["Body"].read)
        return body.decode("utf-8")


@lru_cache
def get_cold_storage() -> ColdStorage:
    return ColdStorage()
