from wi_data_access.pipeline import Step

from ..context import IngestionContext


class BuildIngestedResult(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.result = {
            "status": "ingested",
            "is_new": ctx.is_new,
            "document_id": str(ctx.document_id),
            "graphiti_episode_uuid": ctx.episode_uuid,
            # title/source_id: every processor (see processors/gmail.py,
            # processors/calendar.py) sets these generically regardless of
            # connector type - carried into the result so sync/runner.py's
            # per-item IngestionItemEvent logging has something readable to
            # show ("Email: ...", "Calendar Event: ...") without needing to
            # know each connector's raw item shape itself.
            "title": (ctx.processed or {}).get("title"),
            "source_id": (ctx.processed or {}).get("source_id"),
        }
