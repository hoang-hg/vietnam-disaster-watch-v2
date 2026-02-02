"""Core functionality for the application."""

# Import database first to avoid circular imports
from .config import Settings, settings
from .database import (
    Base,
    engine,
    AsyncSessionLocal,
    get_db,
    # Sync for backward compatibility during migration
    sync_engine,
    SessionLocal,
    get_db_sync,
)
from .exceptions import (
    BaseAPIException,
    NotFoundError,
    ValidationError,
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    RateLimitError,
    InternalServerError,
)

# Import core modules
from . import auth, broadcast, sources, ws

__all__ = [
    "settings",
    "Settings",
    "Base",
    "engine",
    "AsyncSessionLocal",
    "get_db",
    "sync_engine",
    "SessionLocal",
    "get_db_sync",
    "BaseAPIException",
    "NotFoundError",
    "ValidationError",
    "AuthenticationError",
    "AuthorizationError",
    "ConflictError",
    "RateLimitError",
    "InternalServerError",
    "auth",
    "broadcast",
    "sources",
    "ws",
]
