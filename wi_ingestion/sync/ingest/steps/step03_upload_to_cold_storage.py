from wi_data_access.pipeline import Step
from wi_data_access.storage import get_cold_storage

from ..context import IngestionContext


class UploadToColdStorage(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.content_location = await get_cold_storage().put_ingestion_document_content(
            ctx.doc_id, ctx.content
        )
