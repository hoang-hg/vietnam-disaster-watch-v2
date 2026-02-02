"""Blacklist repository - Data access layer for blacklisted articles."""

from typing import Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import Blacklist


class BlacklistRepository(BaseRepository[Blacklist]):
    """Repository for Blacklist model."""

    def __init__(self, session: AsyncSession):
        super().__init__(Blacklist, session)

    async def get_by_news_hash(self, news_hash: str) -> Optional[Blacklist]:
        """Get blacklist entry by news hash."""
        result = await self.session.execute(
            select(Blacklist).filter(Blacklist.news_hash == news_hash)
        )
        return result.scalar_one_or_none()

    async def exists_by_news_hash(self, news_hash: str) -> bool:
        """Check if news hash is blacklisted."""
        return await self.exists(news_hash=news_hash)

    async def get_all_hashes(self) -> list[str]:
        """Get all blacklisted news hashes."""
        result = await self.session.execute(select(Blacklist.news_hash))
        return [row[0] for row in result.fetchall()]
