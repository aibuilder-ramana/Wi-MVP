"""Database session access for the ingestion pipeline.

Postgres connection lifecycle is owned by wi_data_access; re-exported here so
existing `from .config.database import ...` call sites keep working.
"""
from wi_data_access.utils.database import DatabaseManager, db_manager, get_db

__all__ = ["DatabaseManager", "db_manager", "get_db"]
