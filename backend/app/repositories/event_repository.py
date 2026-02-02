"""Event repository - Data access layer for events."""

from datetime import datetime, timedelta
from typing import List, Optional, Tuple
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .base import BaseRepository
from ..models import Event


class EventRepository(BaseRepository[Event]):
    """Repository for Event model."""

    def __init__(self, session: AsyncSession):
        super().__init__(Event, session)

    async def get_with_visibility_filter(
        self,
        is_admin: bool = False,
        limit: int = 50,
        offset: int = 0,
        after_id: Optional[int] = None,
        hours: Optional[int] = None,
        disaster_type: Optional[str] = None,
        province: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        q: Optional[str] = None,
        min_lat: Optional[float] = None,
        max_lat: Optional[float] = None,
        min_lon: Optional[float] = None,
        max_lon: Optional[float] = None,
        sort: str = "impact",
    ) -> List[Event]:
        """
        Get events with visibility and dashboard filters applied.

        Args:
            is_admin: Whether user is admin (affects visibility)
            limit: Maximum number of events
            offset: Offset for pagination
            after_id: Keyset pagination
            hours: Filter events updated in last N hours
            disaster_type: Filter by disaster type
            province: Filter by province
            start_date: Filter events started after this date
            end_date: Filter events started before this date
            q: Search query
            min_lat/max_lat/min_lon/max_lon: Bounding box filter
            sort: Sort order ("impact", "latest", "start")
        """
        stmt = select(Event)

        # Apply visibility filter
        if not is_admin:
            stmt = stmt.filter(
                or_(
                    Event.confidence >= 0.8,
                    (Event.needs_verification.is_(False)) & (Event.sources_count >= 2),
                )
            )

        # Apply dashboard filters (Decision 18)
        from ..core.sources import DISASTER_GROUPS

        major_hazards = list(DISASTER_GROUPS.keys())
        dec18_filter = or_(
            Event.disaster_type.in_(major_hazards),
            (
                func.coalesce(Event.deaths, 0)
                + func.coalesce(Event.missing, 0)
                + func.coalesce(Event.injured, 0)
                + func.coalesce(Event.damage_billion_vnd, 0)
            )
            > 0,
            Event.confidence >= 1.0,
        )

        stmt = stmt.filter(Event.disaster_type != "unknown", Event.sources_count > 0, dec18_filter)

        # BBox filtering
        if min_lat is not None:
            stmt = stmt.filter(Event.lat >= min_lat)
        if max_lat is not None:
            stmt = stmt.filter(Event.lat <= max_lat)
        if min_lon is not None:
            stmt = stmt.filter(Event.lon >= min_lon)
        if max_lon is not None:
            stmt = stmt.filter(Event.lon <= max_lon)

        # Date filtering
        if start_date or end_date:
            if start_date:
                stmt = stmt.filter(Event.last_updated_at >= start_date)
            if end_date:
                stmt = stmt.filter(Event.started_at < end_date)
        elif hours:
            since = datetime.now().replace(tzinfo=None) - timedelta(hours=hours)
            stmt = stmt.filter(Event.last_updated_at >= since)

        if disaster_type:
            stmt = stmt.filter(Event.disaster_type == disaster_type)
        if province:
            stmt = stmt.filter(Event.province == province)
        if q:
            from ..utils.nlp import strip_accents

            q_clean = strip_accents(q).lower()
            stmt = stmt.filter(or_(Event.title.ilike(f"%{q}%"), Event.title.ilike(f"%{q_clean}%")))

        # Sorting
        if sort == "latest":
            stmt = stmt.order_by(desc(Event.started_at), desc(Event.last_updated_at))
        elif sort == "start":
            stmt = stmt.order_by(desc(Event.started_at))
        else:
            # Sort by impact + confidence
            stmt = stmt.order_by(
                desc(
                    func.coalesce(Event.deaths, 0) * 10
                    + func.coalesce(Event.missing, 0) * 8
                    + func.coalesce(Event.damage_billion_vnd, 0)
                ),
                desc(Event.confidence),
            )

        if after_id is not None and sort not in ["impact", "latest"]:
            stmt = stmt.filter(Event.id < after_id)

        stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_with_filters(self, is_admin: bool = False, **filters) -> int:
        """Count events matching filters."""
        from sqlalchemy import func

        stmt = select(func.count(Event.id))

        # Apply same filters as get_with_visibility_filter
        if not is_admin:
            stmt = stmt.filter(
                or_(
                    Event.confidence >= 0.8,
                    (Event.needs_verification.is_(False)) & (Event.sources_count >= 2),
                )
            )

        from ...core.sources import DISASTER_GROUPS

        major_hazards = list(DISASTER_GROUPS.keys())
        dec18_filter = or_(
            Event.disaster_type.in_(major_hazards),
            (
                func.coalesce(Event.deaths, 0)
                + func.coalesce(Event.missing, 0)
                + func.coalesce(Event.injured, 0)
                + func.coalesce(Event.damage_billion_vnd, 0)
            )
            > 0,
            Event.confidence >= 1.0,
        )

        stmt = stmt.filter(Event.disaster_type != "unknown", Event.sources_count > 0, dec18_filter)

        result = await self.session.execute(stmt)
        return result.scalar() or 0
