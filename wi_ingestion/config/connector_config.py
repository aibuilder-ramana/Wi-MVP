"""Connector configuration models."""
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field
from enum import Enum


class ConnectorType(str, Enum):
    GMAIL = "gmail"
    CALENDAR = "calendar"
    DRIVE = "drive"


class GmailConnectorConfig(BaseModel):
    """Gmail connector configuration."""
    max_results_per_page: int = Field(default=100, ge=1, le=500)
    max_fetch_days: int = Field(default=365, ge=1, le=3650)
    batch_size: int = Field(default=50, ge=1, le=200)
    include_spam_trash: bool = False
    label_filter: List[str] = Field(default_factory=list)
    rate_limit_per_minute: int = Field(default=100, ge=1, le=1000)
    max_concurrent_requests: int = Field(default=5, ge=1, le=20)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_backoff_base: float = Field(default=2.0, ge=0.5, le=10.0)
    retry_max_backoff: float = Field(default=60.0, ge=1.0, le=300.0)


class CalendarConnectorConfig(BaseModel):
    """Calendar connector configuration."""
    max_results_per_page: int = Field(default=250, ge=1, le=2500)
    max_fetch_days: int = Field(default=365, ge=1, le=3650)
    batch_size: int = Field(default=50, ge=1, le=200)
    calendar_ids: List[str] = Field(default_factory=list)  # Empty = all calendars
    exclude_cancelled: bool = True
    rate_limit_per_minute: int = Field(default=100, ge=1, le=1000)
    max_concurrent_requests: int = Field(default=5, ge=1, le=20)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_backoff_base: float = Field(default=2.0, ge=0.5, le=10.0)
    retry_max_backoff: float = Field(default=60.0, ge=1.0, le=300.0)


class DriveConnectorConfig(BaseModel):
    """Drive connector configuration."""
    max_results_per_page: int = Field(default=100, ge=1, le=1000)
    max_fetch_days: int = Field(default=365, ge=1, le=3650)
    batch_size: int = Field(default=50, ge=1, le=200)
    drive_id: Optional[str] = None  # Specific drive, or None for My Drive
    include_trashed: bool = False
    file_types: List[str] = Field(default_factory=list)  # Empty = all types
    max_file_size: int = Field(default=50 * 1024 * 1024, ge=1024)  # 50MB default
    rate_limit_per_minute: int = Field(default=100, ge=1, le=1000)
    max_concurrent_requests: int = Field(default=5, ge=1, le=20)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_backoff_base: float = Field(default=2.0, ge=0.5, le=10.0)
    retry_max_backoff: float = Field(default=60.0, ge=1.0, le=300.0)


class ConnectorConfigs(BaseModel):
    """All connector configurations."""
    gmail: GmailConnectorConfig = Field(default_factory=GmailConnectorConfig)
    calendar: CalendarConnectorConfig = Field(default_factory=CalendarConnectorConfig)
    drive: DriveConnectorConfig = Field(default_factory=DriveConnectorConfig)
    
    def get(self, connector_type: str) -> Optional[BaseModel]:
        """Get config for a specific connector type."""
        return getattr(self, connector_type, None)


class ConnectorSettings(BaseModel):
    """All connector settings loaded from config."""
    connectors: ConnectorConfigs = Field(default_factory=ConnectorConfigs)
    
    # Global settings
    global_rate_limit_per_minute: int = Field(default=200, ge=1, le=5000)
    global_max_concurrent: int = Field(default=10, ge=1, le=50)
    default_max_fetch_days: int = Field(default=365, ge=1, le=3650)
    
    def get_connector_config(self, connector_type: str) -> Optional[BaseModel]:
        """Get config for a specific connector."""
        return self.connectors.get(connector_type)