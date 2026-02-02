"""CrawlerStatus repository - Data access layer for crawler status tracking."""

from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import CrawlerStatus


class CrawlerStatusRepository(BaseRepository[CrawlerStatus]):
    """Repository for CrawlerStatus model."""

    def __init__(self, session: AsyncSession):
        super().__init__(CrawlerStatus, session)

    async def get_by_source_name(self, source_name: str) -> Optional[CrawlerStatus]:
        """Get crawler status by source name."""
        result = await self.session.execute(
            select(CrawlerStatus).filter(CrawlerStatus.source_name == source_name)
        )
        return result.scalar_one_or_none()

    async def get_all(self) -> List[CrawlerStatus]:
        """Get all crawler statuses."""
        result = await self.session.execute(select(CrawlerStatus))
        return list(result.scalars().all())

    async def upsert(self, source_name: str, **kwargs) -> CrawlerStatus:
        """Create or update crawler status."""
        existing = await self.get_by_source_name(source_name)
        if existing:
            # Update existing
            for key, value in kwargs.items():
                if hasattr(existing, key):
                    setattr(existing, key, value)
            await self.session.flush()
            await self.session.refresh(existing)
            return existing
        else:
            # Create new
            return await self.create(source_name=source_name, **kwargs)
