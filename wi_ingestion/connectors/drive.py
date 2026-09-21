"""Drive connector implementation with generic sync tracking (stub)."""
from typing import Any, Dict, List, Optional, AsyncIterator
from datetime import datetime
import uuid
import re

from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from .base import (
    BaseConnector, ConnectorConfig, SyncWindow, RawData,
    ConnectorRegistry, ConnectorConfig as BaseConnectorConfig,
    SyncWindow as BaseSyncWindow, RawData as BaseRawData,
    ConnectorConfig as BaseConnectorConfig
)
from wi_data_access.config import get_settings as get_data_access_settings


class DriveConnector(BaseConnector):
    """Google Drive connector with generic sync tracking."""
    
    CONNECTOR_TYPE = "drive"
    # The broad "drive" scope added 2026-09 (new connections now request it
    # instead of drive.readonly, ahead of write-capable use cases) -
    # drive.readonly kept here too so an already-granted connection's scope
    # still matches and this connector keeps getting initialized without
    # forcing a reconnect. This connector itself still only reads.
    REQUIRED_SCOPES = [
        "https://www.googleapis.com/auth/drive.readonly",
        "https://www.googleapis.com/auth/drive",
    ]
    
    def __init__(self, config: ConnectorConfig, sync_state: Optional[Dict[str, Any]] = None):
        super().__init__(config, sync_state)
        self._service = None
        self._credentials = None
    
    def _load_connector_config(self):
        """Load Drive-specific configuration."""
        self.max_results_per_page = self.config.config.get("max_results_per_page", 100)
        self.max_fetch_days = self.config.config.get("max_fetch_days", 365)
        self.batch_size = self.config.config.get("batch_size", 50)
        self.drive_id = self.config.config.get("drive_id")  # Specific drive, or None for My Drive
        self.include_trashed = self.config.config.get("include_trashed", False)
        self.file_types = self.config.config.get("file_types", [])  # Empty = all types
        self.max_file_size = self.config.config.get("max_file_size", 50 * 1024 * 1024)  # 50MB
    
    @property
    def connector_type(self) -> str:
        return self.CONNECTOR_TYPE
    
    @property
    def required_scopes(self) -> List[str]:
        return self.REQUIRED_SCOPES
    
    async def authenticate(self) -> bool:
        """Authenticate and build Drive service."""
        try:
            google_config = get_data_access_settings().google
            self._credentials = Credentials(
                token=self.config.access_token,
                refresh_token=self.config.refresh_token,
                token_uri="https://oauth2.googleapis.com/token",
                client_id=google_config.client_id,
                client_secret=google_config.client_secret,
                scopes=self.config.scopes
            )
            
            if self._credentials.expired and self._credentials.refresh_token:
                self._credentials.refresh(Request())
                self.config.access_token = self._credentials.token
            
            self._service = build('drive', 'v3', credentials=self._credentials, cache_discovery=False)
            return True
        except Exception as e:
            print(f"Drive authentication failed: {e}")
            return False
    
    async def fetch_incremental(
        self,
        window: Optional[SyncWindow] = None
    ) -> AsyncIterator[Dict]:
        """Fetch incremental changes using change log."""
        if not self._service:
            await self.authenticate()
        
        if window is None:
            window = await self.get_sync_window()
        
        page_token = self.sync_state.last_sync_token
        
        try:
            while True:
                changes = self._service.changes().list(
                    pageToken=page_token,
                    spaces='drive',
                    fields='nextPageToken,newStartPageToken,changes(fileId,removed,file(id,name,mimeType,modifiedTime,parents,owners,size,md5Checksum,webViewLink))',
                    includeRemoved=True,
                    restrictToMyDrive=self.drive_id is None
                ).execute()
                
                for change in changes.get('changes', []):
                    if change.get('removed'):
                        yield {
                            'id': change['fileId'],
                            'removed': True,
                            'change_type': 'deleted'
                        }
                    else:
                        file = change.get('file')
                        if file:
                            raw_data = self._parse_file(file)
                            if raw_data:
                                yield raw_data
                
                page_token = changes.get('nextPageToken')
                if not page_token:
                    break
            
            # Update sync token
            if 'newStartPageToken' in changes:
                self.sync_state.update_sync_token(changes['newStartPageToken'])
                
        except Exception as e:
            self.sync_state.record_error(e)
    
    async def fetch_full(
        self,
        window: SyncWindow
    ) -> AsyncIterator[Dict]:
        """Fetch all files (for initial sync).

        window is required - the caller (pipeline.run_full_sync) always
        has an explicit one from the job message, so there's no "now" for
        this connector to fall back to computing itself.
        """
        page_token = None
        while True:
            try:
                query_parts = []
                if window.start:
                    query_parts.append(f"modifiedTime > '{window.start.isoformat()}'")
                if window.end:
                    query_parts.append(f"modifiedTime < '{window.end.isoformat()}'")
                if not self.include_trashed:
                    query_parts.append("trashed = false")
                
                query = " and ".join(query_parts) if query_parts else None
                
                results = self._service.files().list(
                    q=query,
                    pageSize=self.max_results_per_page,
                    pageToken=page_token,
                    fields='nextPageToken,files(id,name,mimeType,modifiedTime,parents,owners,size,md5Checksum,webViewLink,size,trashed)',
                    orderBy='modifiedTime asc'
                ).execute()
                
                for file in results.get('files', []):
                    raw_data = self._parse_file(file)
                    if raw_data:
                        yield raw_data
                
                page_token = results.get('nextPageToken')
                if not page_token:
                    break
                    
            except Exception as e:
                self.sync_state.record_error(e)
    
    async def fetch_range(
        self,
        start: datetime,
        end: datetime,
        page_token: Optional[str] = None
    ) -> AsyncIterator[Dict]:
        """Fetch files for a specific time range."""
        window = SyncWindow(start=start, end=end, page_token=page_token)
        async for item in self.fetch_full(window):
            yield item
    
    def _parse_file(self, file: Dict) -> Optional[Dict]:
        """Parse Drive file into structured format."""
        try:
            # Check file type filter
            mime_type = file.get('mimeType', '')
            if self.file_types and not any(ft in mime_type for ft in self.file_types):
                return None
            
            # Check file size
            size = int(file.get('size', 0))
            if size > self.max_file_size:
                return None
            
            return {
                'id': file['id'],
                'name': file.get('name', ''),
                'mime_type': mime_type,
                'file_type': self._get_file_type(mime_type),
                'parent_ids': file.get('parents', []),
                'drive_id': file.get('driveId'),
                'owners': file.get('owners', []),
                'web_view_link': file.get('webViewLink', ''),
                'size_bytes': int(file.get('size', 0)),
                'md5_checksum': file.get('md5Checksum', ''),
                'created_time': file.get('createdTime'),
                'modified_time': file.get('modifiedTime'),
                'trashed': file.get('trashed', False),
                'version': file.get('version', ''),
                'head_revision_id': file.get('headRevisionId', ''),
                'is_deleted': file.get('trashed', False),
                'raw_metadata': file
            }
        except Exception as e:
            self.sync_state.record_error(e)
            return None
    
    def _get_file_type(self, mime_type: str) -> str:
        """Determine file type from MIME type."""
        if mime_type.startswith('application/vnd.google-apps.'):
            if 'document' in mime_type:
                return 'GOOGLE_DOC'
            elif 'spreadsheet' in mime_type:
                return 'GOOGLE_SHEET'
            elif 'presentation' in mime_type:
                return 'GOOGLE_SLIDE'
            elif 'folder' in mime_type:
                return 'FOLDER'
        elif mime_type == 'application/pdf':
            return 'PDF'
        elif mime_type.startswith('image/'):
            return 'IMAGE'
        return 'OTHER'
    
    async def get_sync_state(self) -> Dict[str, Any]:
        """Get current sync state for persistence."""
        return self.get_sync_state_for_persistence()
    
    async def set_sync_state(self, state: Dict[str, Any]) -> None:
        """Set sync state from persisted data."""
        self.sync_state = SyncStateTracker.from_dict(state)
    
    async def test_connection(self) -> bool:
        """Test if the connector is working."""
        try:
            if not self._service:
                await self.authenticate()
            about = self._service.about().get(fields='user').execute()
            return 'user' in about
        except:
            return False


# Register the connector
ConnectorRegistry.register("drive", DriveConnector)