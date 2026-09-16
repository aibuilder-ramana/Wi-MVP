from wi_data_access.pipeline import Step

from ..context import IngestionContext


class BuildIngestedResult(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.result = {
            "status": "ingested",
            "is_new": ctx.is_new,
            "document_id": str(ctx.document_id),
            "graphiti_episode_uuid": ctx.episode_uuid,
        }
