import uuid

from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from .... import persistence
from ....connectors.base import ConnectorRegistry
from ..context import IngestionContext


class PersistSourceRow(Step[IngestionContext]):
    """Fast transaction: persist the source row, and check whether this
    exact content has already been fully graphed - no slow external call
    held open behind this. Setting ctx.result here is what lets
    already-graphed content skip every step after this one.
    """

    async def run(self, ctx: IngestionContext) -> None:
        persist_fn = ConnectorRegistry.get_persist_fn(ctx.connector_type)
        if persist_fn is None:
            raise NotImplementedError(f"{ctx.connector_type} processing is not implemented yet")

        async with db_manager.session() as session:
            source_row, is_new, reference_time = await persist_fn(
                session, ctx.user_id, ctx.connection_id, ctx.raw_item
            )
            ctx.source_row_id = source_row.id
            ctx.reference_time = reference_time
            ctx.is_new = is_new
            ctx.rescheduled_from = getattr(source_row, "_rescheduled_from", None)
            existing = await persistence.get_ingestion_document(
                session, ctx.connector_type, ctx.source_row_id
            )
            already_graphed = (
                existing is not None
                and existing.content_hash == ctx.content_hash
                and existing.graphiti_episode_uuid is not None
            )
            if already_graphed:
                ctx.result = {
                    "status": "unchanged",
                    "is_new": is_new,
                    "document_id": str(existing.id),
                    "graphiti_episode_uuid": existing.graphiti_episode_uuid,
                    # Same title/source_id fields step07 sets for the normal
                    # path - see its comment for why. Without these here too,
                    # every already-graphed item (the common case on a
                    # repeat sync) showed up in the dashboard's item-level
                    # view with no title at all.
                    "title": (ctx.processed or {}).get("title"),
                    "source_id": (ctx.processed or {}).get("source_id"),
                }
                return
            ctx.doc_id = existing.id if existing is not None else uuid.uuid4()
