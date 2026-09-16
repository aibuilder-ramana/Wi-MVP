"""process_and_ingest (see runner.py's SyncRunner) runs steps.INGEST_PIPELINE,
an ordered list of Step (see wi_data_access.pipeline) - each one reads/
writes the shared IngestionContext (context.py). One file per step, under
steps/. See steps/__init__.py's module docstring in this directory - see
runner.py's module docstring for the crash-resumability rationale behind
why each step opens its own short Postgres transaction instead of one
shared across steps.
"""
from wi_data_access.pipeline import run_pipeline

from .context import IngestionContext
from .steps import INGEST_PIPELINE

__all__ = ["IngestionContext", "INGEST_PIPELINE", "run_ingest_pipeline"]


async def run_ingest_pipeline(ctx: IngestionContext) -> IngestionContext:
    await run_pipeline(INGEST_PIPELINE, ctx, is_done=lambda c: c.result is not None)
    return ctx
