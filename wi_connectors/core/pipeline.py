"""Public entry point: wires connection setup and the sync work loop together.

The actual logic lives in sync/ (connections.py, runner.py) and
persistence.py - this class is deliberately thin, just the API that
main.py's endpoints call.
"""
import asyncio
import logging
import uuid
from typing import Any, Dict, List, Optional

from wi_common.db.models import GoogleConnection
from wi_common.google import GoogleOAuthManager
from wi_connectors.core.connector import BaseConnector, ConnectorRegistry

from .google_connections import initialize_connectors as _initialize_connectors
from .google_connections import load_active_connections as _load_active_connections
from .lock import sync_lock
from .runner import SyncRunner

logger = logging.getLogger("wi_connectors.core.pipeline")


class IngestionPipeline:
    """Orchestrates: load connections -> authenticate connectors -> sync ->
    IngestionDocument (ids only) + ingestion event carrying the content
    (wi_rag does the graph write)."""

    def __init__(self):
        self.connectors: dict[str, BaseConnector] = {}
        self.oauth_manager = GoogleOAuthManager()
        self.runner = SyncRunner()

    async def load_active_connections(self, user_id: uuid.UUID) -> list[GoogleConnection]:
        """Load the user's active Google connections, ready for initialize_connectors."""
        return await _load_active_connections(user_id)

    async def initialize_connectors(
        self,
        user_id: uuid.UUID,
        connections: list[GoogleConnection],
    ):
        """Authenticate one connector per connection, keep the result for
        _run_locked_sync to look up by type."""
        self.connectors = await _initialize_connectors(self.oauth_manager, user_id, connections)
        return self.connectors

    async def _run_locked_sync(
        self,
        user_id: uuid.UUID,
        connector_type: str,
        sync_type: str,
        make_items,
    ) -> dict[str, Any] | None:
        """One connector_type's sync, guarded by a per-(user, connector_type)
        lock so two notifications arriving together can't run the same
        mailbox's sync twice at once. `make_items(connector)` builds the
        fetch call lazily, after the connector's been resolved, so a
        missing connector never touches it.
        """
        connector = self.connectors.get(connector_type)
        if not connector:
            return None

        async with sync_lock(user_id, connector_type) as acquired:
            if not acquired:
                return {
                    "processed": 0, "errors": 0,
                    "skipped": "another sync for this connection is already in progress",
                }
            try:
                return await self.runner.sync_connector(
                    user_id, connector, connector_type, sync_type, make_items(connector),
                )
            except Exception as e:
                logger.exception("sync crashed", extra={"user_id": str(user_id), "connector_type": connector_type})
                return {"processed": 0, "errors": 1, "error": str(e)}

    async def _run_for_each_connector_type(
        self, user_id: uuid.UUID, connector_types: list[str], sync_type: str, make_items,
    ) -> dict[str, Any]:
        outcomes = await asyncio.gather(*(
            self._run_locked_sync(user_id, connector_type, sync_type, make_items)
            for connector_type in connector_types
        ))
        return {
            connector_type: outcome
            for connector_type, outcome in zip(connector_types, outcomes)
            if outcome is not None
        }

    async def run_incremental_sync(
        self,
        user_id: uuid.UUID,
        connector_types: list[str] | None = None
    ) -> dict[str, Any]:
        """Run incremental sync for every requested connector_type
        concurrently - see _run_locked_sync for the per-type locking this
        relies on to stay safe.
        """
        connector_types = connector_types or ConnectorRegistry.list_registered()
        return await self._run_for_each_connector_type(
            user_id, connector_types, "INCREMENTAL",
            lambda connector: connector.fetch_new_items_since_checkpoint(),
        )
