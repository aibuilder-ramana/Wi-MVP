"""Base processor interface for data processing."""
from abc import ABC, abstractmethod
from typing import Any, Dict

from ..connectors.base import ConnectorType


class BaseProcessor(ABC):
    """Normalizes raw connector data into (content, title, metadata) for the graph."""

    def __init__(self, connector_type: ConnectorType):
        self.connector_type = connector_type

    @abstractmethod
    async def process(self, raw_data: Dict[str, Any]) -> Dict[str, Any]:
        """Return {source_id, content, title, timestamp, metadata} for raw_data."""
