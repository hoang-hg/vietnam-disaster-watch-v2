"""CrowdsourcedReport repository - Data access layer for crowdsourced reports."""

from typing import List, Optional
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import CrowdsourcedReport


class CrowdsourcedReportRepository(BaseRepository[CrowdsourcedReport]):
    """Repository for CrowdsourcedReport model."""

    def __init__(self, session: AsyncSession):
        super().__init__(CrowdsourcedReport, session)

    async def get_by_event_id(self, event_id: int) -> List[CrowdsourcedReport]:
        """Get reports by event ID."""
        result = await self.session.execute(
            select(CrowdsourcedReport)
            .filter(CrowdsourcedReport.event_id == event_id)
            .order_by(desc(CrowdsourcedReport.created_at))
        )
        return list(result.scalars().all())

    async def get_by_user_id(self, user_id: int) -> List[CrowdsourcedReport]:
        """Get reports by user ID."""
        result = await self.session.execute(
            select(CrowdsourcedReport)
            .filter(CrowdsourcedReport.user_id == user_id)
            .order_by(desc(CrowdsourcedReport.created_at))
        )
        return list(result.scalars().all())

    async def get_by_status(self, status: str, limit: int = 100) -> List[CrowdsourcedReport]:
        """Get reports by status."""
        result = await self.session.execute(
            select(CrowdsourcedReport)
            .filter(CrowdsourcedReport.status == status)
            .order_by(desc(CrowdsourcedReport.created_at))
            .limit(limit)
        )
        return list(result.scalars().all())

    async def update_by_event_id(self, event_id: int, **kwargs) -> int:
        """Update all reports for an event."""
        from sqlalchemy import update

        update_data = {k: v for k, v in kwargs.items() if v is not None}
        if not update_data:
            return 0

        stmt = (
            update(CrowdsourcedReport)
            .filter(CrowdsourcedReport.event_id == event_id)
            .values(**update_data)
            .execution_options(synchronize_session="fetch")
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.rowcount
