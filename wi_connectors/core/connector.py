"""The interface every connector implements (BaseConnector), plus its
config and checkpoint objects. A connector only FETCHES raw items; the
shared code does the rest - the sync loop (core/sync.py), one item at a
time (core/ingest.py), checkpoints (core/persistence.py), Kafka
(core/kafka.py). New sources register in core/sources.py.
"""
import uuid
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, AsyncIterator, Self

from wi_connectors.config import get_settings


class SyncStateTracker:
    """Tracks sync state for a connector including last fetch time and range."""
    
    def __init__(self) -> None:
        self.last_fetch_at: datetime | None = None
        self.last_fetch_range_start: datetime | None = None
        self.last_fetch_range_end: datetime | None = None
        self.last_sync_token: str | None = None
        self.last_sync_at: datetime | None = None
        self.sync_status: str = "INITIAL_SYNC"
        self.last_error: str | None = None
        self.last_error_at: datetime | None = None
        self.total_records_fetched: int = 0
        self.total_records_processed: int = 0
    
    def update_sync_token(self, token: str) -> None:
        """Update the sync token for incremental sync."""
        self.last_sync_token = token
        self.last_sync_at = datetime.now(UTC)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for persistence."""
        return {
            "last_fetch_at": self.last_fetch_at.isoformat() if self.last_fetch_at else None,
            "last_fetch_range_start": self.last_fetch_range_start.isoformat() if self.last_fetch_range_start else None,
            "last_fetch_range_end": self.last_fetch_range_end.isoformat() if self.last_fetch_range_end else None,
            "last_sync_token": self.last_sync_token,
            "last_sync_at": self.last_sync_at.isoformat() if self.last_sync_at else None,
            "sync_status": self.sync_status,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at.isoformat() if self.last_error_at else None,
            "total_records_fetched": self.total_records_fetched,
            "total_records_processed": self.total_records_processed,
        }
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyncStateTracker":
        tracker = cls()
        tracker.last_fetch_at = datetime.fromisoformat(data["last_fetch_at"]) if data.get("last_fetch_at") else None
        tracker.last_fetch_range_start = datetime.fromisoformat(data["last_fetch_range_start"]) if data.get("last_fetch_range_start") else None
        tracker.last_fetch_range_end = datetime.fromisoformat(data["last_fetch_range_end"]) if data.get("last_fetch_range_end") else None
        tracker.last_sync_token = data.get("last_sync_token")
        tracker.last_sync_at = datetime.fromisoformat(data["last_sync_at"]) if data.get("last_sync_at") else None
        tracker.sync_status = data.get("sync_status", "INITIAL_SYNC")
        tracker.last_error = data.get("last_error")
        tracker.last_error_at = datetime.fromisoformat(data["last_error_at"]) if data.get("last_error_at") else None
        tracker.total_records_fetched = data.get("total_records_fetched", 0)
        tracker.total_records_processed = data.get("total_records_processed", 0)
        return tracker


class ConnectorConfig:
    """Configuration for a connector loaded from config."""
    
    def __init__(  # noqa: PLR0913 - a config value object; every field is passed by name
        self,
        connector_type: str,
        connection_id: uuid.UUID,
        user_id: uuid.UUID,
        access_token: str,
        refresh_token: str,
        scopes: list[str],
        config: dict[str, Any] | None = None
    ):
        self.connector_type = connector_type
        self.connection_id = connection_id
        self.user_id = user_id
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.scopes = scopes
        self.config = config or {}

        # Every fallback below only fires if the caller's config dict
        # omits the key - core/connections.py (the real caller) always
        # supplies all of them, sourced from SyncTuningConfig (env-var
        # backed, see config/__init__.py) - these are just a safety net for
        # any other caller that constructs a ConnectorConfig directly.
        sync_settings = get_settings().sync
        self.max_results_per_page = self.config.get(
            "max_results_per_page", sync_settings.max_results_per_page
        )
        self.batch_size = self.config.get("batch_size", sync_settings.batch_size)
        self.enable_push_notifications = self.config.get("enable_push_notifications", True)

        # Rate limiting - read by core/retry.py. Fetching is sequential per
        # connector, so there is no concurrent-request count to bound.
        self.rate_limit_per_minute = self.config.get(
            "rate_limit_per_minute", sync_settings.rate_limit_per_minute
        )

        # Retry config
        self.max_retries = self.config.get("max_retries", sync_settings.max_retries)
        self.retry_backoff_base = self.config.get(
            "retry_backoff_base", sync_settings.retry_backoff_base
        )
        self.retry_max_backoff = self.config.get(
            "retry_max_backoff", sync_settings.retry_max_backoff
        )


class BaseConnector(ABC):
    """Base interface for all connectors with generic sync state tracking."""
    
    # Connector type identifier (override in subclass)
    CONNECTOR_TYPE: str = ""
    
    # Required OAuth scopes for this connector
    REQUIRED_SCOPES: list[str] = []

    def __init__(
        self,
        config: ConnectorConfig,
        sync_state: dict[str, Any] | None = None
    ):
        self.config = config
        self.sync_state = SyncStateTracker.from_dict(sync_state) if sync_state else SyncStateTracker()
        # Built by authenticate(); the Google client objects are dynamic.
        self._service: Any = None
        self._credentials: Any = None
        
        # Load connector-specific config
        self._load_connector_config()
    
    def _load_connector_config(self) -> None:  # noqa: B027 - optional hook, subclasses override only if needed
        """Load connector-specific configuration from config."""
        # Override in subclass for connector-specific config
        pass
    
    @property
    def connector_type(self) -> str:
        return self.CONNECTOR_TYPE or self.__class__.__name__.replace("Connector", "").lower()
    
    @abstractmethod
    async def authenticate(self) -> bool:
        """Authenticate and refresh tokens if needed."""
        pass
    
    @abstractmethod
    def fetch_new_items_since_checkpoint(self) -> AsyncIterator[Any]:
        """Fetch incremental data using sync tokens."""
        pass

    @abstractmethod
    async def get_sync_state(self) -> dict[str, Any]:
        """Get current sync state for persistence."""
        pass

    def get_sync_state_for_persistence(self) -> dict[str, Any]:
        """Get sync state for persistence to database."""
        return {
            **self.sync_state.to_dict(),
            "connector_type": self.connector_type,
            "updated_at": datetime.now(UTC).isoformat(),
        }
    
    async def __aenter__(self) -> Self:
        await self.authenticate()
        return self
    
    async def __aexit__(  # noqa: B027 - no-op default, subclasses may close clients
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass
