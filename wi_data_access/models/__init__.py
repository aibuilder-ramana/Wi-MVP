"""Data-access models package: the single source of truth for Wi's Postgres schema.

Organized by domain rather than one file: identity (user, google_connection),
per-source data (gmail, calendar, drive), the canonical ingestion artifact
(ingestion), and operational/audit records (operational). Every model still
shares one Base/metadata, so cross-file ForeignKey references ("users.id"
etc.) resolve normally as long as this module is imported first.
"""
from .base import Base, BaseModel, UUIDMixin, TimestampMixin, SoftDeleteMixin, SoftDeleteModel
from .enums import (
    UserStatus,
    GoogleConnectionStatus,
    GmailSyncStatus,
    CalendarSyncStatus,
    CalendarEventStatus,
    DriveSyncStatus,
    DriveFileType,
    DriveScopeType,
    SourceType,
    SyncJobStatus,
    SyncJobType,
    OAuthEventType,
)
from .user import User
from .google_connection import GoogleConnection
from .gmail import GmailThread, GmailMessage, GmailSyncState
from .calendar import CalendarSyncState, CalendarEvent
from .drive import DriveSyncState, DriveFile
from .ingestion import IngestionDocument
from .operational import SyncJob, OAuthEvent, QueryEvent, IngestionItemEvent, EndpointCheckEvent
from .waitlist import WaitlistEntry
from .finance import FinancialTransaction
from .topic_link import TopicLink
from .expertise import (
    ExpertiseTopic,
    ExpertisePerson,
    ExpertiseSourceObject,
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePersonTopicScore,
)
__all__ = [
    "Base", "BaseModel", "UUIDMixin", "TimestampMixin", "SoftDeleteMixin", "SoftDeleteModel",
    "UserStatus", "GoogleConnectionStatus", "GmailSyncStatus",
    "CalendarSyncStatus", "CalendarEventStatus", "DriveSyncStatus",
    "DriveFileType", "DriveScopeType", "SourceType", "SyncJobStatus", "SyncJobType",
    "OAuthEventType",
    "User", "GoogleConnection", "GmailThread", "GmailMessage", "GmailSyncState",
    "CalendarEvent", "CalendarSyncState", "DriveFile", "DriveSyncState",
    "IngestionDocument", "SyncJob", "OAuthEvent", "QueryEvent", "IngestionItemEvent",
    "EndpointCheckEvent", "WaitlistEntry",
    "FinancialTransaction", "TopicLink",
    "ExpertiseTopic", "ExpertisePerson", "ExpertiseSourceObject", "ExpertiseClaim",
    "ExpertiseClaimEvidence", "ExpertisePersonTopicScore",
]
# DemoRecommendationCache/DemoAnswerCache moved to
# demo.wi_data_access_demo.models.demo_cache 2026-10-12, alongside every
# other demo-account-specific file - see wi_ingestion/migrations/env.py
# for why they still need an explicit import there to stay registered on
# Base.metadata for Alembic, now that this package no longer imports them
# as a side effect of importing wi_data_access.models.
