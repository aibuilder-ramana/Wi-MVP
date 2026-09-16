from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from .... import persistence
from ..context import IngestionContext


class MarkGraphSynced(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        async with db_manager.session() as session:
            await persistence.mark_graphiti_episode_synced(session, ctx.document_id, ctx.episode_uuid)
