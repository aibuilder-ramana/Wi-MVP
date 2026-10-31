"""Public entry point: wires connection setup and the sync work loop together.

The actual logic lives in sync/ (connections.py, runner.py) and
persistence.py - this class is deliberately thin, just the API that
main.py's endpoints call.
"""
import asyncio
from typing import Any, Dict, List, Optional
from datetime import datetime
import uuid

from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.graphiti import get_graph_service
from wi_data_access.models import GoogleConnection

from ..connectors.base import BaseConnector, ConnectorRegistry, SyncWindow
from .connections import initialize_connectors as _initialize_connectors
from .connections import load_active_connections as _load_active_connections
from .lock import sync_lock
from .runner import SyncRunner


class IngestionPipeline:
    """Orchestrates: load connections -> authenticate connectors -> sync -> persist + graph."""

    def __init__(self):
        self.connectors: Dict[str, BaseConnector] = {}
        self.oauth_manager = GoogleOAuthManager()
        self.runner = SyncRunner(graph_service=get_graph_service())

    async def load_active_connections(self, user_id: uuid.UUID) -> List[GoogleConnection]:
        """Load the user's active Google connections, ready for initialize_connectors."""
        return await _load_active_connections(user_id)

    async def initialize_connectors(
        self,
        user_id: uuid.UUID,
        connections: List[GoogleConnection],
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
    ) -> Optional[Dict[str, Any]]:
        """One connector_type's guarded sync - see run_incremental_sync's
        docstring for why the lock exists. Factored out so
        run_incremental_sync/trigger_sync can run every connector_type for
        a connection concurrently (asyncio.gather) instead of one at a time:
        gmail/calendar don't depend on each other's output, and each
        holds its own connector_type-scoped lock, so nothing here is
        actually serialized by needing to be. `make_items(connector)` builds
        the fetch_new_items_since_checkpoint()/fetch_all_items_in_date_range(window) call lazily, after the
        connector's been resolved, so a missing connector never touches it.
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
                return {"processed": 0, "errors": 1, "error": str(e)}

    async def _run_for_each_connector_type(
        self, user_id: uuid.UUID, connector_types: List[str], sync_type: str, make_items,
    ) -> Dict[str, Any]:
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
        connector_types: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Run incremental sync for every requested connector_type
        concurrently - see _run_locked_sync for the per-type locking this
        relies on to stay safe.
        """
        connector_types = connector_types or ConnectorRegistry.list_registered()
        return await self._run_for_each_connector_type(
            user_id, connector_types, "INCREMENTAL",
            lambda connector: connector.fetch_new_items_since_checkpoint(),
        )

    async def trigger_sync(
        self,
        user_id: uuid.UUID,
        from_date: datetime,
        to_date: datetime,
        connector_types: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Run a sync over an explicit date window for every requested
        connector_type concurrently - this is the one and only explicitly-
        triggered sync; the first-time connect backfill is just this,
        called with a 60/90-day window.

        from_date/to_date come from the caller (main.py's /sync/trigger,
        itself just resolving a day-count into absolute dates) - this
        method never computes "now" or a default lookback itself, so the
        exact same call always does the exact same thing regardless of
        when it happens to run.
        """
        connector_types = connector_types or ConnectorRegistry.list_registered()
        window = SyncWindow(start=from_date, end=to_date)
        return await self._run_for_each_connector_type(
            user_id, connector_types, "TRIGGERED",
            lambda connector: connector.fetch_all_items_in_date_range(window),
        )

    async def process_single_item(
        self,
        user_id: uuid.UUID,
        connection_id: uuid.UUID,
        connector_type: str,
        item_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Process a single item from a connector."""
        return await self.runner.process_and_ingest(user_id, connection_id, connector_type, item_data)
