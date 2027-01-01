"""Data-access models package: the single source of truth for Wi's Postgres schema.

Organized by domain rather than one file: identity (user, google_connection),
per-source data (gmail, calendar) plus one shared sync checkpoint
(sync_state), the canonical ingestion artifact
(ingestion), and operational/audit records (operational). Every model still
shares one Base/metadata, so cross-file ForeignKey references ("users.id"
etc.) resolve normally as long as this module is imported first.
"""
from .agent_action import PendingActionStatus, PendingAgentAction
from .auth_state import AuthLoginCode, AuthRateLimit, AuthUsedToken
from .base import Base, BaseModel, SoftDeleteMixin, SoftDeleteModel, TimestampMixin, UUIDMixin
from .conversation_state import (
    CLARIFICATION_SCOPES,
    CLARIFICATION_STATUSES,
    ChatSearchEntry,
    ClarificationAnswer,
    MemoryExtractionJob,
)
from .credits import CreditTransaction, CreditWallet
from .enums import (
    CalendarEventStatus,
    GoogleConnectionStatus,
    SourceType,
    SwiggyConnectionStatus,
    SyncStatus,
    UserStatus,
)
from .expert import (
    Expert,
    ExpertConsent,
    ExpertCredential,
    ExpertCredentialFile,
    ExpertExpertise,
    ExpertIdentityCheck,
    ExpertOffering,
    ExpertPhoto,
    ExpertSource,
    TaxonomyDomain,
    TaxonomyExpertise,
)
from .expert_calendar import (
    ExpertAvailability,
    ExpertBookingJob,
    ExpertCalendarAlert,
    ExpertCalendarWatch,
    ExpertConsultation,
    ExpertExtraOpening,
    ExpertTimeOff,
)
from .expert_chat import (
    ChatLink,
    ChatListPref,
    ExpertChat,
    ExpertChatMessage,
    ExpertTwin,
)
from .expert_suggestion import ExpertSuggestion
from .expert_twin import (
    TwinChunk,
    TwinExample,
    TwinLearned,
    TwinProfileCard,
    TwinQuestionSet,
    TwinRule,
    TwinSource,
    TwinTestRun,
)
from .expertise import (
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseSourceObject,
    ExpertiseTopic,
)
from .google_connection import GoogleConnection
from .inbound_message import InboundMessage
from .ingestion import IngestionDocument
from .ingestion_event import IngestionEvent
from .memory import MEMORY_SOURCES, UserMemory, UserPreference, UserProfileImport
from .nudge import (
    DeadlineIntakeStat,
    DeadlineSuggestion,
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
    SuggestionPreference,
    SuggestionStatus,
)
from .operational import (
    ExpertRecommendation,
    LLMDailySpend,
    LLMUsageDaily,
    QueryEvent,
)
from .problem import PROBLEM_CHANNELS, PROBLEM_STATUSES, Problem, ProblemMessage
from .swiggy_connection import SwiggyConnection
from .sync_state import ConnectorSyncState
from .topic_alias import TopicAlias
from .topic_link import TopicLink
from .user import User
from .waitlist import WaitlistEntry
from .whatsapp_verification import VERIFY_STATUSES, WhatsAppVerification

__all__ = [
    "CreditTransaction", "CreditWallet",
    "VERIFY_STATUSES",
    "WhatsAppVerification",
    "PROBLEM_CHANNELS",
    "PROBLEM_STATUSES",
    "Problem",
    "ProblemMessage",
    "ExpertSuggestion",
    "AuthLoginCode",
    "AuthRateLimit",
    "AuthUsedToken",
    "Base", "BaseModel", "UUIDMixin", "TimestampMixin", "SoftDeleteMixin", "SoftDeleteModel",
    "UserStatus", "GoogleConnectionStatus", "SwiggyConnectionStatus", "SyncStatus",
    "CalendarEventStatus", "SourceType",
    "User", "GoogleConnection", "SwiggyConnection", "ConnectorSyncState",
    "IngestionDocument", "IngestionEvent",
    "QueryEvent",
    "ExpertRecommendation", "LLMDailySpend", "LLMUsageDaily", "WaitlistEntry",
    "TopicAlias", "TopicLink",
    "Expert", "ExpertSource", "ExpertOffering", "ExpertConsent", "ExpertIdentityCheck",
    "ExpertExpertise", "ExpertCredential", "ExpertCredentialFile", "ExpertPhoto", "TaxonomyDomain", "TaxonomyExpertise",
    "ExpertTwin", "ExpertChat", "ExpertChatMessage", "ChatLink", "ChatListPref",
    "ExpertAvailability", "ExpertTimeOff", "ExpertConsultation",
    "ExpertExtraOpening", "ExpertCalendarAlert", "ExpertCalendarWatch", "ExpertBookingJob",
    "TwinSource", "TwinLearned", "TwinChunk", "TwinExample", "TwinRule",
    "TwinProfileCard", "TwinTestRun", "TwinQuestionSet",
    "ExpertiseTopic", "ExpertisePerson", "ExpertiseSourceObject", "ExpertiseClaim",
    "ExpertiseClaimEvidence", "ExpertisePersonTopicScore",
    "PendingAgentAction", "PendingActionStatus",
    "InboundMessage",
    "UserMemory",
    "ChatSearchEntry",
    "ClarificationAnswer",
    "MemoryExtractionJob",
    "CLARIFICATION_STATUSES",
    "CLARIFICATION_SCOPES", "UserPreference", "UserProfileImport", "MEMORY_SOURCES",
    "Nudge", "NudgeAuditEvent", "NudgeDeliveryAttempt", "NudgeKind", "NudgeListSnapshot",
    "NudgeOccurrence", "NudgeOperation", "NudgePreference", "NudgeRuntimeFlag", "NudgeState", "NudgeStatusEvent",
    "OccurrenceState", "DeadlineSuggestion", "SuggestionPreference", "DeadlineIntakeStat", "SuggestionDelivery", "SuggestionStatus",
]
