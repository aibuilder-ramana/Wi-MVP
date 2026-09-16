"""A simple registry of a user's already-authenticated connectors.

sync/connections.py's initialize_connectors() does the actual work of
constructing and authenticating each connector; this just holds onto the
resulting instances for pipeline.py to look up by type. It does not
construct or authenticate connectors itself - a connector that was never
registered (because initialize_connectors never authenticated it) is
simply absent, not lazily and incorrectly reconstructed from scratch.
"""
from typing import Dict, Optional

from .base import BaseConnector


class ConnectorManager:
    """Holds one authenticated connector per type, for the current request."""

    def __init__(self):
        self.connectors: Dict[str, BaseConnector] = {}

    def register_connector(self, connector_type: str, connector: BaseConnector) -> None:
        self.connectors[connector_type] = connector

    def get_connector(self, connector_type: str) -> Optional[BaseConnector]:
        return self.connectors.get(connector_type)
