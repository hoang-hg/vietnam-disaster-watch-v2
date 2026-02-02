"""Base model class for all database models."""

from sqlalchemy.orm import DeclarativeBase

from app.core.database import Base as DatabaseBase

# Re-export Base from core.database for convenience
# This allows models to import from app.models.base instead of app.core.database
Base = DatabaseBase

__all__ = ["Base"]
