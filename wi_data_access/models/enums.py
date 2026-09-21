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


class GmailSyncStatus(str, enum.Enum):
    INITIAL_SYNC = "INITIAL_SYNC"
    SYNCING = "SYNCING"
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"
    REAUTH_REQUIRED = "REAUTH_REQUIRED"
    FULL_RESYNC_REQUIRED = "FULL_RESYNC_REQUIRED"


class CalendarSyncStatus(str, enum.Enum):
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


class DriveSyncStatus(str, enum.Enum):
    INITIAL_SYNC = "INITIAL_SYNC"
    SYNCING = "SYNCING"
    ACTIVE = "ACTIVE"
    FAILED = "FAILED"
    FULL_RESYNC_REQUIRED = "FULL_RESYNC_REQUIRED"


class DriveFileType(str, enum.Enum):
    FOLDER = "FOLDER"
    GOOGLE_DOC = "GOOGLE_DOC"
    GOOGLE_SHEET = "GOOGLE_SHEET"
    GOOGLE_SLIDE = "GOOGLE_SLIDE"
    PDF = "PDF"
    IMAGE = "IMAGE"
    OTHER = "OTHER"


class DriveScopeType(str, enum.Enum):
    MY_DRIVE = "MY_DRIVE"
    SHARED_DRIVE = "SHARED_DRIVE"


class SourceType(str, enum.Enum):
    GMAIL_MESSAGE = "GMAIL_MESSAGE"
    CALENDAR_EVENT = "CALENDAR_EVENT"
    DRIVE_FILE = "DRIVE_FILE"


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
