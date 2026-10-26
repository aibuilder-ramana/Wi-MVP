"""Data-access models package: the single source of truth for Wi's Postgres schema.

Organized by domain rather than one file: identity (user, google_connection),
per-source data (gmail, calendar) plus one shared sync checkpoint
(sync_state), the canonical ingestion artifact
(ingestion), and operational/audit records (operational). Every model still
shares one Base/metadata, so cross-file ForeignKey references ("users.id"
etc.) resolve normally as long as this module is imported first.
"""
from .base import Base, BaseModel, UUIDMixin, TimestampMixin, SoftDeleteMixin, SoftDeleteModel
from .enums import (
    UserStatus,
    GoogleConnectionStatus,
    SyncStatus,
    CalendarEventStatus,
    SourceType,
    SyncJobStatus,
    SyncJobType,
    OAuthEventType,
)
from .user import User
from .google_connection import GoogleConnection
from .gmail import GmailThread, GmailMessage
from .calendar import CalendarEvent
from .sync_state import ConnectorSyncState
from .ingestion import IngestionDocument
from .operational import (
    SyncJob,
    OAuthEvent,
    QueryEvent,
    IngestionItemEvent,
    EndpointCheckEvent,
    WhatsAppLinkCode,
    WhatsAppConnectToken,
)
from .waitlist import WaitlistEntry
from .topic_alias import TopicAlias
from .topic_link import TopicLink
from .expertise import (
    ExpertiseTopic,
    ExpertisePerson,
    ExpertiseSourceObject,
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePersonTopicScore,
)
from .agent_action import PendingAgentAction, PendingActionStatus

__all__ = [
    "Base", "BaseModel", "UUIDMixin", "TimestampMixin", "SoftDeleteMixin", "SoftDeleteModel",
    "UserStatus", "GoogleConnectionStatus", "SyncStatus",
    "CalendarEventStatus", "SourceType", "SyncJobStatus", "SyncJobType",
    "OAuthEventType",
    "User", "GoogleConnection", "GmailThread", "GmailMessage",
    "CalendarEvent", "ConnectorSyncState",
    "IngestionDocument", "SyncJob", "OAuthEvent", "QueryEvent", "IngestionItemEvent",
    "EndpointCheckEvent", "WhatsAppLinkCode", "WhatsAppConnectToken", "WaitlistEntry",
    "TopicAlias", "TopicLink",
    "ExpertiseTopic", "ExpertisePerson", "ExpertiseSourceObject", "ExpertiseClaim",
    "ExpertiseClaimEvidence", "ExpertisePersonTopicScore",
    "PendingAgentAction", "PendingActionStatus",
]
