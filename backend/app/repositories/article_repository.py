"""Article repository - Data access layer for articles."""

from typing import List, Optional
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from .base import BaseRepository
from ..models import Article


class ArticleRepository(BaseRepository[Article]):
    """Repository for Article model."""

    def __init__(self, session: AsyncSession):
        super().__init__(Article, session)

    async def get_latest(
        self,
        limit: int = 50,
        disaster_type: Optional[str] = None,
        province: Optional[str] = None,
        exclude_unknown: bool = False,
        after_id: Optional[int] = None,
        q: Optional[str] = None,
    ) -> List[Article]:
        """
        Get latest approved articles with optional filtering.

        Args:
            limit: Maximum number of articles to return
            disaster_type: Filter by disaster type
            province: Filter by province
            exclude_unknown: Exclude articles with unknown disaster type
            after_id: Keyset pagination - return articles with ID < after_id
            q: Search query for title
        """
        stmt = (
            select(Article)
            .filter(Article.status == "approved")
            .options(defer(Article.full_text))
            .order_by(desc(Article.published_at))
        )

        if q:
            from ..utils.nlp import strip_accents

            q_clean = strip_accents(q).lower()
            stmt = stmt.filter(
                or_(Article.title.ilike(f"%{q}%"), Article.title.ilike(f"%{q_clean}%"))
            )

        if after_id is not None:
            stmt = stmt.filter(Article.id < after_id)

        if disaster_type:
            stmt = stmt.filter(Article.disaster_type == disaster_type)

        if province:
            stmt = stmt.filter(Article.province == province)

        if exclude_unknown:
            stmt = stmt.filter(Article.disaster_type != "unknown")

        stmt = stmt.limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_event_id(
        self, event_id: int, limit: int = 50, allowed_statuses: Optional[List[str]] = None
    ) -> List[Article]:
        """Get articles by event ID."""
        if allowed_statuses is None:
            allowed_statuses = ["approved"]

        stmt = (
            select(Article)
            .filter(Article.event_id == event_id, Article.status.in_(allowed_statuses))
            .options(defer(Article.full_text))
            .order_by(desc(Article.published_at))
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_by_event_id(
        self, event_id: int, allowed_statuses: Optional[List[str]] = None
    ) -> int:
        """Count articles by event ID."""
        if allowed_statuses is None:
            allowed_statuses = ["approved"]

        stmt = select(func.count(Article.id)).filter(
            Article.event_id == event_id, Article.status.in_(allowed_statuses)
        )
        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def count_sources_by_event_id(self, event_id: int) -> int:
        """Count distinct sources for articles in an event."""
        stmt = select(func.count(func.distinct(Article.source))).filter(
            Article.event_id == event_id, Article.status.in_(["approved", "pending"])
        )
        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def get_latest_image_by_event_id(self, event_id: int) -> Optional[Article]:
        """Get latest article with image for an event."""
        stmt = (
            select(Article)
            .filter(
                Article.event_id == event_id,
                Article.image_url.isnot(None),
                Article.status == "approved",
            )
            .order_by(desc(Article.published_at))
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_by_event_id(self, event_id: int, **kwargs) -> int:
        """Update all articles for an event."""
        from sqlalchemy import update

        update_data = {k: v for k, v in kwargs.items() if v is not None}
        if not update_data:
            return 0

        stmt = (
            update(Article)
            .filter(Article.event_id == event_id)
            .values(**update_data)
            .execution_options(synchronize_session="fetch")
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.rowcount
