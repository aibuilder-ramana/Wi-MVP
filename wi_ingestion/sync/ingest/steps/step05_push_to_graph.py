from wi_data_access.pipeline import Step

from ..context import IngestionContext


class PushToGraph(Step[IngestionContext]):
    """The actual graph write - Graphiti's LLM extraction + embedding, the
    multi-second-to-tens-of-seconds (or much longer, relayed) part this
    whole step split exists to keep out of a held-open Postgres
    transaction.
    """

    async def run(self, ctx: IngestionContext) -> None:
        episode_result = await ctx.graph_service.add_episode(
            user_id=ctx.user_id,
            name=ctx.processed.get("title", "Untitled"),
            episode_body=ctx.content,
            source_description=f"{ctx.connector_type} via Wi ingestion",
            reference_time=ctx.reference_time,
            connector_type=ctx.connector_type,
        )
        ctx.episode_uuid = str(episode_result.episode.uuid)
