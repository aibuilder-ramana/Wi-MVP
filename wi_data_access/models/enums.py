"""Canonical enum definitions shared by all data-access entities."""
import enum


class UserStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    SUSPENDED = "SUSPENDED"
    DELETED = "DELETED"


class GoogleConnectionStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    REAUTH_REQUIRED = "REAUTH_REQUIRED"
    DISCONNECTED = "DISCONNECTED"
    ERROR = "ERROR"


class SyncStatus(str, enum.Enum):
    """ConnectorSyncState.sync_status - shared by every connector type."""
    INITIAL_SYNC = "INITIAL_SYNC"
    SYNCING = "SYNCING"
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"
    REAUTH_REQUIRED = "REAUTH_REQUIRED"
    FULL_RESYNC_REQUIRED = "FULL_RESYNC_REQUIRED"


class CalendarEventStatus(str, enum.Enum):
    CONFIRMED = "CONFIRMED"
    TENTATIVE = "TENTATIVE"
    CANCELLED = "CANCELLED"


class SourceType(str, enum.Enum):
    GMAIL_MESSAGE = "GMAIL_MESSAGE"
    CALENDAR_EVENT = "CALENDAR_EVENT"


class SyncJobStatus(str, enum.Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class SyncJobType(str, enum.Enum):
    INITIAL = "INITIAL"
    INCREMENTAL = "INCREMENTAL"
    FULL_RESYNC = "FULL_RESYNC"


class OAuthEventType(str, enum.Enum):
    CONNECTED = "CONNECTED"
    REAUTHORIZED = "REAUTHORIZED"
    TOKEN_REFRESH_FAILED = "TOKEN_REFRESH_FAILED"
    REAUTH_REQUIRED = "REAUTH_REQUIRED"
    DISCONNECTED = "DISCONNECTED"
    REVOKED = "REVOKED"


# No EntityType/RelationType enum here: Graphiti's LLM extraction names
# entities and relationships freely rather than picking from a fixed
# taxonomy we'd have to invent and maintain ourselves.
