"""Public entry point: wires connection setup and the sync work loop together.

The actual logic lives in sync/ (state.py, connections.py, runner.py) - this
class is deliberately thin, just the API that main.py's endpoints call.
"""
from typing import Any, Dict, List, Optional
from datetime import datetime
import uuid

from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.graphiti import get_graph_service
from wi_data_access.models import GoogleConnection

from ..connectors.base import ConnectorRegistry, SyncWindow
from ..connectors.manager import ConnectorManager
from .. import sync
from ..sync import SyncRunner
from ..sync.lock import sync_lock


class IngestionPipeline:
    """Orchestrates: load connections -> authenticate connectors -> sync -> persist + graph."""

    def __init__(self):
        self.connector_manager = ConnectorManager()
        self.oauth_manager = GoogleOAuthManager()
        self.runner = SyncRunner(graph_service=get_graph_service())

    async def load_active_connections(self, user_id: uuid.UUID) -> List[GoogleConnection]:
        """Load the user's active Google connections, ready for initialize_connectors."""
        return await sync.load_active_connections(user_id)

    async def initialize_connectors(
        self,
        user_id: uuid.UUID,
        connections: List[GoogleConnection],
    ):
        """Authenticate one connector per connection and register it for sync."""
        return await sync.initialize_connectors(
            self.oauth_manager, self.connector_manager, user_id, connections
        )

    async def run_incremental_sync(
        self,
        user_id: uuid.UUID,
        connector_types: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Run incremental sync for specified connectors.

        Each connector_type is guarded by sync_lock(user_id, connector_type)
        - see sync/lock.py for why: this is what stops the 3-hour cron's
        sweep from racing a connect-time full sync (or another incremental
        run) for the same connection, which would otherwise let both pass
        the "not yet graphed" check for the same document and create
        duplicate episodes in the graph. A connection already being synced
        elsewhere is skipped, not queued or waited on - the next sweep
        picks it up.
        """
        results = {}
        connector_types = connector_types or ConnectorRegistry.list_registered()

        for connector_type in connector_types:
            connector = self.connector_manager.get_connector(connector_type)
            if not connector:
                continue

            async with sync_lock(user_id, connector_type) as acquired:
                if not acquired:
                    results[connector_type] = {
                        "processed": 0, "errors": 0,
                        "skipped": "another sync for this connection is already in progress",
                    }
                    continue

                try:
                    results[connector_type] = await self.runner.sync_connector(
                        user_id, connector, connector_type, "INCREMENTAL",
                        connector.fetch_incremental(),
                    )
                except Exception as e:
                    results[connector_type] = {"processed": 0, "errors": 1, "error": str(e)}

        return results

    async def run_full_sync(
        self,
        user_id: uuid.UUID,
        from_date: datetime,
        to_date: datetime,
        connector_types: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Run full sync for specified connectors over an explicit window.

        from_date/to_date come from the caller (worker.py, itself just
        relaying what the job message said) - this method never computes
        "now" or a default lookback itself, so the exact same call always
        does the exact same thing regardless of when it happens to run.
        """
        results = {}
        connector_types = connector_types or ConnectorRegistry.list_registered()
        window = SyncWindow(start=from_date, end=to_date)

        for connector_type in connector_types:
            connector = self.connector_manager.get_connector(connector_type)
            if not connector:
                continue

            async with sync_lock(user_id, connector_type) as acquired:
                if not acquired:
                    results[connector_type] = {
                        "processed": 0, "errors": 0,
                        "skipped": "another sync for this connection is already in progress",
                    }
                    continue

                try:
                    results[connector_type] = await self.runner.sync_connector(
                        user_id, connector, connector_type, "FULL_RESYNC",
                        connector.fetch_full(window),
                    )
                except Exception as e:
                    results[connector_type] = {"processed": 0, "errors": 1, "error": str(e)}

        return results

    async def process_single_item(
        self,
        user_id: uuid.UUID,
        connection_id: uuid.UUID,
        connector_type: str,
        item_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Process a single item from a connector."""
        return await self.runner.process_and_ingest(user_id, connection_id, connector_type, item_data)
