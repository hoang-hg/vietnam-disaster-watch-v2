"""Notification repository - Data access layer for user notifications."""

from typing import List, Optional
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import Notification


class NotificationRepository(BaseRepository[Notification]):
    """Repository for Notification model."""

    def __init__(self, session: AsyncSession):
        super().__init__(Notification, session)

    async def get_by_user_id(
        self, user_id: int, is_read: Optional[bool] = None, limit: int = 100
    ) -> List[Notification]:
        """Get notifications for a user."""
        stmt = (
            select(Notification)
            .filter(Notification.user_id == user_id)
            .order_by(desc(Notification.created_at))
        )

        if is_read is not None:
            stmt = stmt.filter(Notification.is_read == is_read)

        stmt = stmt.limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_unread_count(self, user_id: int) -> int:
        """Get count of unread notifications for a user."""
        from sqlalchemy import func

        result = await self.session.execute(
            select(func.count(Notification.id)).filter(
                Notification.user_id == user_id, Notification.is_read == False
            )
        )
        return result.scalar() or 0

    async def mark_as_read(self, notification_id: int, user_id: int) -> Optional[Notification]:
        """Mark a notification as read."""
        notification = await self.get(notification_id)
        if not notification or notification.user_id != user_id:
            return None

        notification.is_read = True
        await self.session.flush()
        await self.session.refresh(notification)
        return notification

    async def mark_all_as_read(self, user_id: int) -> int:
        """Mark all notifications as read for a user."""
        from sqlalchemy import update

        stmt = (
            update(Notification)
            .filter(Notification.user_id == user_id, Notification.is_read == False)
            .values(is_read=True)
            .execution_options(synchronize_session="fetch")
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.rowcount
