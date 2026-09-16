"""Processors: transform raw connector data into Graphiti-ready entities/edges."""
from .base import BaseProcessor
from .registry import ProcessorRegistry
from .gmail import GmailProcessor
from .calendar import CalendarProcessor

__all__ = ["BaseProcessor", "ProcessorRegistry", "GmailProcessor", "CalendarProcessor"]
