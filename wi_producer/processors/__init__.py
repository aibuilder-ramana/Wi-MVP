"""Processors: transform raw connector data into Graphiti-ready entities/edges.

Registration/lookup lives entirely in connectors.base.ConnectorRegistry
(each connector module calls ConnectorRegistry.register(processor=...)) -
there used to be a second, parallel ProcessorRegistry here too, but
nothing ever actually consulted it (confirmed via grep: zero callers
outside its own definition), so it was dead code, removed 2026-10-22.
"""
from .gmail import GmailProcessor
from .calendar import CalendarProcessor

__all__ = ["GmailProcessor", "CalendarProcessor"]
