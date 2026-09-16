"""Processor registry for managing data processors."""
from typing import Dict, Type
from ..connectors.base import ConnectorType
from .base import BaseProcessor
from .gmail import GmailProcessor
from .calendar import CalendarProcessor


class ProcessorRegistry:
    """Registry for managing data processors."""
    
    _processors: Dict[ConnectorType, Type] = {}
    
    @classmethod
    def register(cls, connector_type: ConnectorType, processor_class: Type):
        cls._processors[connector_type] = processor_class
    
    @classmethod
    def get(cls, connector_type: ConnectorType) -> Type:
        if connector_type not in cls._processors:
            raise ValueError(f"No processor registered for {connector_type}")
        return cls._processors[connector_type]
    
    @classmethod
    def create(cls, connector_type: ConnectorType) -> BaseProcessor:
        processor_class = cls.get(connector_type)
        return processor_class()


# Register default processors
ProcessorRegistry.register(ConnectorType.GMAIL, GmailProcessor)
ProcessorRegistry.register(ConnectorType.CALENDAR, CalendarProcessor)
# ProcessorRegistry.register(ConnectorType.DRIVE, DriveProcessor)  # When implemented