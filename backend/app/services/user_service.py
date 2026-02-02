"""User service - Business logic layer for user operations."""

from datetime import datetime, timedelta, timezone
from typing import List, Optional
from sqlalchemy import select, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..repositories.user_repository import UserRepository
from ..models import (
    CrowdsourcedReport,
    Event,
    EventFollow,
    Notification,
    RescueHotline,
)
from ..schemas import (
    CrowdsourcedReportOut,
    CrowdsourcedReportCreate,
    EventOut,
    NotificationOut,
    RescueHotlineOut,
)
from ..utils.cache import cache


class UserService:
    """Service for user-related business logic."""

    def __init__(self, user_repository: UserRepository, session: AsyncSession):
        """
        Initialize user service.

        Args:
            user_repository: User repository instance
            session: Database session (for other models)
        """
        self.user_repo = user_repository
        self.session = session

    async def submit_crowdsource_report(
        self,
        report_data: CrowdsourcedReportCreate,
        user_id: Optional[int] = None,
    ) -> CrowdsourcedReport:
        """
        Submit a crowdsource report with duplicate check.

        Args:
            report_data: Report data
            user_id: Optional user ID

        Returns:
            Created or existing report
        """
        # Check for duplicate submission (last 5 minutes)
        cutoff_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=5)
        stmt = select(CrowdsourcedReport).filter(
            or_(
                CrowdsourcedReport.phone == report_data.phone,
                CrowdsourcedReport.user_id == (user_id if user_id else -1),
            ),
            CrowdsourcedReport.description == report_data.description,
            CrowdsourcedReport.created_at > cutoff_time,
        )
        result = await self.session.execute(stmt)
        recent_check = result.scalar_one_or_none()

        if recent_check:
            return recent_check

        # Create new report
        db_report = CrowdsourcedReport(user_id=user_id, **report_data.model_dump())
        self.session.add(db_report)
        await self.session.commit()
        await self.session.refresh(db_report)

        # Invalidate caches
        cache.delete_match("map_*")

        return db_report

    async def get_approved_reports(
        self,
        min_lat: Optional[float] = None,
        max_lat: Optional[float] = None,
        min_lon: Optional[float] = None,
        max_lon: Optional[float] = None,
    ) -> List[CrowdsourcedReportOut]:
        """Get approved crowdsource reports with optional bbox filter."""
        from ..utils.cache import cache

        cache_key = f"crowd_apprv_v1_{min_lat}_{max_lat}_{min_lon}_{max_lon}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        stmt = select(CrowdsourcedReport).filter(CrowdsourcedReport.status == "approved")

        if min_lat is not None:
            stmt = stmt.filter(CrowdsourcedReport.lat >= min_lat)
        if max_lat is not None:
            stmt = stmt.filter(CrowdsourcedReport.lat <= max_lat)
        if min_lon is not None:
            stmt = stmt.filter(CrowdsourcedReport.lon >= min_lon)
        if max_lon is not None:
            stmt = stmt.filter(CrowdsourcedReport.lon <= max_lon)

        stmt = stmt.order_by(CrowdsourcedReport.created_at.desc()).limit(200)
        result = await self.session.execute(stmt)
        reports = result.scalars().all()

        # Cache results
        cache.set(cache_key, reports, ttl=60)
        return [CrowdsourcedReportOut.model_validate(r) for r in reports]

    async def toggle_event_follow(
        self,
        user_id: int,
        event_id: int,
    ) -> dict[str, str]:
        """
        Toggle follow status for an event.

        Returns:
            {"status": "followed"} or {"status": "unfollowed"}
        """
        # Check if event exists
        event = await self.session.execute(select(Event.id).filter(Event.id == event_id))
        if not event.scalar_one_or_none():
            raise ValueError("Event not found")

        # Check if already following
        follow_result = await self.session.execute(
            select(EventFollow).filter(
                EventFollow.user_id == user_id, EventFollow.event_id == event_id
            )
        )
        follow = follow_result.scalar_one_or_none()

        if follow:
            await self.session.delete(follow)
            await self.session.commit()
            return {"status": "unfollowed"}
        else:
            db_follow = EventFollow(user_id=user_id, event_id=event_id)
            self.session.add(db_follow)
            await self.session.commit()
            return {"status": "followed"}

    async def get_followed_events(self, user_id: int) -> List[EventOut]:
        """Get events followed by user."""
        stmt = (
            select(Event)
            .join(EventFollow, EventFollow.event_id == Event.id)
            .filter(EventFollow.user_id == user_id)
        )
        result = await self.session.execute(stmt)
        events = result.scalars().all()
        return [EventOut.model_validate(e) for e in events]

    async def is_following_event(self, user_id: int, event_id: int) -> bool:
        """Check if user is following an event."""
        result = await self.session.execute(
            select(EventFollow.id).filter(
                EventFollow.user_id == user_id, EventFollow.event_id == event_id
            )
        )
        return result.scalar_one_or_none() is not None

    async def get_notifications(self, user_id: int, limit: int = 50) -> List[NotificationOut]:
        """Get user notifications."""
        stmt = (
            select(Notification)
            .filter(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        notifications = result.scalars().all()
        return [NotificationOut.model_validate(n) for n in notifications]

    async def get_unread_count(self, user_id: int) -> int:
        """Get count of unread notifications."""
        result = await self.session.execute(
            select(func.count(Notification.id)).filter(
                Notification.user_id == user_id, Notification.is_read == False
            )
        )
        return result.scalar() or 0

    async def mark_notification_read(self, user_id: int, notification_id: int) -> bool:
        """Mark a notification as read."""
        result = await self.session.execute(
            select(Notification).filter(
                Notification.id == notification_id, Notification.user_id == user_id
            )
        )
        notification = result.scalar_one_or_none()

        if not notification:
            return False

        notification.is_read = True
        await self.session.commit()
        return True

    async def mark_all_notifications_read(self, user_id: int) -> bool:
        """Mark all notifications as read."""
        stmt = select(Notification).filter(
            Notification.user_id == user_id, Notification.is_read == False
        )
        result = await self.session.execute(stmt)
        notifications = result.scalars().all()

        for notif in notifications:
            notif.is_read = True

        await self.session.commit()
        return True
