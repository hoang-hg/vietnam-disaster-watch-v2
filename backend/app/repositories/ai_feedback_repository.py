"""AiFeedback repository - Data access layer for AI feedback."""

from typing import List, Optional
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import AiFeedback


class AiFeedbackRepository(BaseRepository[AiFeedback]):
    """Repository for AiFeedback model."""

    def __init__(self, session: AsyncSession):
        super().__init__(AiFeedback, session)

    async def get_by_article_id(self, article_id: int) -> List[AiFeedback]:
        """Get feedback by article ID."""
        result = await self.session.execute(
            select(AiFeedback)
            .filter(AiFeedback.article_id == article_id)
            .order_by(desc(AiFeedback.created_at))
        )
        return list(result.scalars().all())

    async def get_by_user_id(self, user_id: int) -> List[AiFeedback]:
        """Get feedback by user ID."""
        result = await self.session.execute(
            select(AiFeedback)
            .filter(AiFeedback.user_id == user_id)
            .order_by(desc(AiFeedback.created_at))
        )
        return list(result.scalars().all())
