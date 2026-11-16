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
)
from .user import User
from .google_connection import GoogleConnection
from .sync_state import ConnectorSyncState
from .ingestion import IngestionDocument
from .ingestion_event import IngestionEvent, IngestionEventCursor, IngestionEventFailure
from .operational import (
    SyncJob,
    QueryEvent,
    IngestionItemEvent,
    ExpertRecommendation,
    LLMDailySpend,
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
from .email_triage import EmailTriage, TriageDecision
from .inbound_message import InboundMessage
from .linkedin_profile import UserLinkedInProfile
from .nudge import (
    DeadlineIntakeStat,
    DeadlineSuggestion,
    SuggestionPreference,
    Nudge,
    NudgeAuditEvent,
    NudgeDeliveryAttempt,
    NudgeKind,
    NudgeListSnapshot,
    NudgeOccurrence,
    NudgeOperation,
    NudgePreference,
    NudgeRuntimeFlag,
    NudgeState,
    NudgeStatusEvent,
    OccurrenceState,
    SuggestionDelivery,
    SuggestionStatus,
)

__all__ = [
    "Base", "BaseModel", "UUIDMixin", "TimestampMixin", "SoftDeleteMixin", "SoftDeleteModel",
    "UserStatus", "GoogleConnectionStatus", "SyncStatus",
    "CalendarEventStatus", "SourceType", "SyncJobStatus", "SyncJobType",
    "User", "GoogleConnection", "ConnectorSyncState",
    "IngestionDocument", "IngestionEvent", "IngestionEventCursor", "IngestionEventFailure",
    "SyncJob", "QueryEvent", "IngestionItemEvent",
    "ExpertRecommendation", "LLMDailySpend", "WaitlistEntry",
    "TopicAlias", "TopicLink",
    "ExpertiseTopic", "ExpertisePerson", "ExpertiseSourceObject", "ExpertiseClaim",
    "ExpertiseClaimEvidence", "ExpertisePersonTopicScore",
    "PendingAgentAction", "PendingActionStatus", "EmailTriage", "TriageDecision",
    "InboundMessage", "UserLinkedInProfile",
    "Nudge", "NudgeAuditEvent", "NudgeDeliveryAttempt", "NudgeKind", "NudgeListSnapshot",
    "NudgeOccurrence", "NudgeOperation", "NudgePreference", "NudgeRuntimeFlag", "NudgeState", "NudgeStatusEvent",
    "OccurrenceState", "DeadlineSuggestion", "SuggestionPreference", "DeadlineIntakeStat", "SuggestionDelivery", "SuggestionStatus",
]
