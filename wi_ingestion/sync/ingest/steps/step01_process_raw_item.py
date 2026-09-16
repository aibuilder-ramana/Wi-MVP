from wi_data_access.pipeline import Step

from ....connectors.base import ConnectorRegistry
from ....utils import hash_content
from ..context import IngestionContext


class ProcessRawItem(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        processor = ConnectorRegistry.get_processor(ctx.connector_type)
        if processor is None:
            raise NotImplementedError(f"{ctx.connector_type} processing is not implemented yet")
        ctx.processed = await processor.process(ctx.raw_item)
        ctx.content = ctx.processed.get("content", "")
        ctx.content_hash = hash_content(ctx.content)
