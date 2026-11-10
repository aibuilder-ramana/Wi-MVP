"""Cold storage: legacy only.

Gmail content is no longer written here - it travels inside the ingestion
event on Kafka (wi_common.events.log). What remains is reading objects
written before that change (for events still pointing at them) and
deleting them (wi_connectors.core.retention).
"""
import asyncio
from functools import lru_cache

import boto3
from botocore.exceptions import ClientError

from ..config import get_settings

_RAW_PREFIX = "raw-messages"


class ColdStorage:
    """A thin, synchronous boto3 wrapper - calls run in a thread via
    asyncio.to_thread so they don't block the event loop, the same
    pattern used for Google API calls in wi_connectors/connectors/retry.py.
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

    def _raw_key(self, document_id) -> str:
        return f"{_RAW_PREFIX}/{document_id}.json"

    async def get_text(self, key: str) -> str:
        await self._ensure_bucket()
        response = await asyncio.to_thread(self._client.get_object, Bucket=self._bucket, Key=key)
        body = await asyncio.to_thread(response["Body"].read)
        return body.decode("utf-8")

    async def delete_document_objects(self, document_id, content_location) -> None:
        """Deletes a document's text and any legacy raw copy. Deleting a key
        that is already gone is not an error, so a re-run is harmless."""
        keys = {content_location, self._raw_key(document_id)} - {"", None}
        response = await asyncio.to_thread(
            self._client.delete_objects,
            Bucket=self._bucket,
            Delete={"Objects": [{"Key": key} for key in sorted(keys)], "Quiet": True},
        )
        errors = response.get("Errors") or []
        if errors:
            raise RuntimeError(f"cold storage delete failed for {document_id}: {errors}")


@lru_cache
def get_cold_storage() -> ColdStorage:
    return ColdStorage()
