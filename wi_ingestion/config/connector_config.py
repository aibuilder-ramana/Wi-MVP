"""Connector type enum, shared by connectors/base.py and processors/registry.py.

The real tunable connector settings (rate limits, batch size, retries,
fetch window) live in SyncTuningConfig (see config/__init__.py) and flow
through connectors/base.py's ConnectorConfig - this used to also define
GmailConnectorConfig/CalendarConnectorConfig/ConnectorConfigs/
ConnectorSettings as a second, parallel config system, but neither
GmailProcessor nor CalendarProcessor ever actually read the config object
they stored, and nothing else constructed one - removed 2026-10-18 as
dead weight rather than wired up, since there was nothing to wire.
"""
from enum import Enum


class ConnectorType(str, Enum):
    GMAIL = "gmail"
    CALENDAR = "calendar"
