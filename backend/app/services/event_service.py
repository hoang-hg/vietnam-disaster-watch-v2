"""Event service - Business logic layer for events."""

import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession

from ..repositories.event_repository import EventRepository
from ..repositories.article_repository import ArticleRepository
from ..schemas import EventOut, EventDetailOut, ArticleOut
from ..utils.cache import cache
from ..utils.nlp import PROVINCES
from ..models import Article

logger = logging.getLogger(__name__)


class EventService:
    """Service for event business logic."""

    def __init__(self, event_repository: EventRepository, article_repository: ArticleRepository):
        """
        Initialize event service.

        Args:
            event_repository: Event repository instance
            article_repository: Article repository instance
        """
        self.event_repo = event_repository
        self.article_repo = article_repository

    def _get_date_range(
        self, hours: int, date: Optional[str], start_date: Optional[str], end_date: Optional[str]
    ) -> tuple[datetime, datetime]:
        """Standardize date range parsing."""
        vn_tz = timezone(timedelta(hours=7))

        def to_utc_naive(dt_vn_naive: datetime) -> datetime:
            return dt_vn_naive.replace(tzinfo=vn_tz).astimezone(timezone.utc).replace(tzinfo=None)

        if start_date or end_date:
            try:
                if start_date:
                    s_vn = datetime.strptime(start_date, "%Y-%m-%d")
                    start = to_utc_naive(s_vn)
                else:
                    start = datetime.min

                if start_date and not end_date:
                    s_vn = datetime.strptime(start_date, "%Y-%m-%d")
                    e_vn = s_vn + timedelta(days=1)
                    end = to_utc_naive(e_vn)
                else:
                    if end_date:
                        e_vn = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
                        end = to_utc_naive(e_vn)
                    else:
                        end = datetime.now(timezone.utc).replace(tzinfo=None)

                return start, end
            except ValueError:
                pass

        elif date:
            try:
                d_vn = datetime.strptime(date, "%Y-%m-%d")
                start = to_utc_naive(d_vn)
                end = to_utc_naive(d_vn + timedelta(days=1))
                return start, end
            except ValueError:
                pass

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        since = now - timedelta(hours=hours)
        return since, now

    async def get_events(
        self,
        is_admin: bool = False,
        limit: int = 50,
        offset: int = 0,
        after_id: Optional[int] = None,
        hours: Optional[int] = None,
        disaster_type: Optional[str] = None,
        province: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        q: Optional[str] = None,
        date: Optional[str] = None,
        quick: Optional[str] = None,
        min_lat: Optional[float] = None,
        max_lat: Optional[float] = None,
        min_lon: Optional[float] = None,
        max_lon: Optional[float] = None,
        sort: str = "impact",
    ) -> List[Dict[str, Any]]:
        """
        Get list of events with filtering, pagination, and enrichment.

        Args:
            is_admin: Whether user is admin (affects visibility and allowed statuses)
            limit: Maximum number of events to return
            offset: Number of events to skip (pagination)
            after_id: Keyset pagination - return events after this ID
            hours: Filter events updated in last N hours
            disaster_type: Filter by disaster type
            province: Filter by province
            start_date: Start date filter (YYYY-MM-DD)
            end_date: End date filter (YYYY-MM-DD)
            q: Search query string
            date: Filter by specific date (YYYY-MM-DD)
            quick: Quick filter preset
            min_lat/max_lat/min_lon/max_lon: Bounding box filter for spatial queries
            sort: Sort order (impact, date, confidence)

        Returns:
            List of event dictionaries with article counts, images, and metadata

        Note:
            Results are cached for 60 seconds. Events are enriched with article counts and images.
        """
        cache_key = f"ev_v2_{limit}_{offset}_{hours}_{disaster_type}_{province}_{start_date}_{end_date}_{q}_{date}_{sort}_{is_admin}_{quick}_{min_lat}_{max_lat}_{min_lon}_{max_lon}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        # Parse date range
        d_start, d_end = self._get_date_range(hours or 24, date, start_date, end_date)

        # Get events from repository
        events = await self.event_repo.get_with_visibility_filter(
            is_admin=is_admin,
            limit=limit,
            offset=offset,
            after_id=after_id,
            hours=hours,
            disaster_type=disaster_type,
            province=province,
            start_date=d_start,
            end_date=d_end,
            q=q,
            min_lat=min_lat,
            max_lat=max_lat,
            min_lon=min_lon,
            max_lon=max_lon,
            sort=sort,
        )

        if not events:
            return []

        # Enrich events with article counts and images
        event_ids = [e.id for e in events]

        # Batch fetch article counts
        from sqlalchemy import select, func

        count_stmt = select(Article.event_id, func.count(Article.id)).filter(
            Article.event_id.in_(event_ids), Article.status == "approved"
        )
        if hours:
            h_start = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
            count_stmt = count_stmt.filter(Article.published_at >= h_start)

        count_stmt = count_stmt.group_by(Article.event_id)
        count_result = await self.event_repo.session.execute(count_stmt)
        counts_map = {row[0]: row[1] for row in count_result.all()}

        # Fetch latest image/source per event
        from sqlalchemy import over, row_number

        subq = (
            select(
                Article.event_id,
                Article.image_url,
                Article.source,
                Article.url,
                row_number()
                .over(
                    partition_by=Article.event_id,
                    order_by=[
                        func.desc(Article.image_url.isnot(None)),
                        func.desc(Article.status == "approved"),
                        func.desc(Article.published_at),
                    ],
                )
                .label("rn"),
            )
            .filter(Article.event_id.in_(event_ids), Article.status.in_(["approved", "pending"]))
            .subquery()
        )

        leads_stmt = select(subq).filter(subq.c.rn == 1)
        leads_result = await self.event_repo.session.execute(leads_stmt)
        leads_map = {
            row.event_id: (row.image_url, row.source, row.url) for row in leads_result.all()
        }

        # Default images
        DEFAULT_IMAGES = {
            "storm": "https://cdnjs.cloudflare.com/ajax/libs/tabler-icons/1.13.0/icons/cloud-storm.svg",
            "flood": "https://cdnjs.cloudflare.com/ajax/libs/tabler-icons/1.13.0/icons/droplet.svg",
            "unknown": "https://cdnjs.cloudflare.com/ajax/libs/tabler-icons/1.13.0/icons/urgent.svg",
        }

        SUB_IMAGES = {
            "hail": "https://cdnjs.cloudflare.com/ajax/libs/tabler-icons/1.13.0/icons/snowflake.svg",
        }

        # Build response
        events_out = []
        for ev in events:
            ev_data = EventOut.model_validate(ev)
            ev_id = ev.id

            ev_data.articles_count = counts_map.get(ev_id, 0)

            img, src, url = leads_map.get(ev_id, (None, None, None))
            ev_data.image_url = img
            ev_data.source = src
            ev_data.source_url = url

            # Fallback image
            if not ev_data.image_url:
                chosen_img = DEFAULT_IMAGES.get(ev.disaster_type, DEFAULT_IMAGES["unknown"])
                if ev.disaster_type == "extreme_weather" and "mưa đá" in (ev.title or "").lower():
                    chosen_img = SUB_IMAGES["hail"]
                ev_data.image_url = chosen_img

            events_out.append(ev_data.model_dump())

        cache.set(cache_key, events_out, ttl=60)
        return events_out

    async def get_event_detail(
        self, event_id: int, limit: int = 50, is_admin: bool = False
    ) -> Optional[Dict[str, Any]]:
        """
        Get event detail with articles.

        Args:
            event_id: Event ID
            limit: Maximum number of articles to return
            is_admin: Whether user is admin (affects visibility and allowed statuses)

        Returns:
            Event detail dictionary with articles, counts, and metadata, or None if not found

        Note:
            Results are cached for 300 seconds. Non-admin users may not see events with low confidence.
        """
        cache_key = f"ev_detail_v3_{event_id}_{is_admin}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        # Get event
        event = await self.event_repo.get_by_id(event_id)
        if not event:
            return None

        # Apply visibility filter
        if not is_admin:
            if event.confidence < 0.8 and (event.needs_verification or event.sources_count < 2):
                return None

        # Get articles using ArticleService
        from ..services.article_service import ArticleService

        article_service = ArticleService(self.article_repo)

        articles = await article_service.get_articles_by_event(
            event_id=event_id, limit=limit, is_admin=is_admin
        )

        total_articles = await article_service.count_articles_by_event(
            event_id=event_id, is_admin=is_admin
        )

        sources_count = await article_service.count_sources_by_event(event_id)

        # Build response
        ev_data = EventDetailOut.model_validate(event)
        ev_data.articles = articles
        ev_data.articles_count = total_articles
        ev_data.sources_count = sources_count

        result = ev_data.model_dump()
        cache.set(cache_key, result, ttl=300)

        return result

    async def update_event(
        self,
        event_id: int,
        update_data: dict,
        admin_id: int,
        admin_email: str,
    ) -> dict[str, any]:
        """
        Update event details with propagation to articles.

        Args:
            event_id: Event ID
            update_data: Dictionary of fields to update
            admin_id: Admin user ID for audit logging
            admin_email: Admin email for audit logging

        Returns:
            Updated event dictionary

        Raises:
            ValueError: If event not found
        """
        from datetime import datetime, timezone
        from ..utils.logging import log_audit
        from ..utils.cache import cache
        from ..services.event_matcher import emit_event_notifications

        # Get event with lock
        event = await self.event_repo.get(event_id)
        if not event:
            raise ValueError("Event not found")

        # Audit logging
        log_audit(
            "manual_correction", admin_id, admin_email, event_id=event_id, details=update_data
        )

        # Apply changes
        old_started_at = event.started_at
        for field, value in update_data.items():
            if hasattr(event, field):
                setattr(event, field, value)

        # Propagate date change to articles if started_at changed
        if "started_at" in update_data and update_data["started_at"]:
            try:
                raw_date = update_data["started_at"]
                if isinstance(raw_date, str):
                    raw_date = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))

                if raw_date.tzinfo is not None:
                    new_date = raw_date.astimezone(timezone.utc).replace(tzinfo=None)
                else:
                    new_date = raw_date

                event.started_at = new_date

                # Update all linked articles published_at
                await self.article_repo.update_by_event_id(event_id=event_id, published_at=new_date)
                logger.info(f"Propagated event date {new_date} to articles for event {event_id}")
            except Exception as e:
                logger.error(f"Failed to propagate date change: {e}")

        # Propagate type and province changes
        if "disaster_type" in update_data and update_data["disaster_type"]:
            try:
                await self.article_repo.update_by_event_id(
                    event_id=event_id, disaster_type=update_data["disaster_type"]
                )
            except Exception as e:
                logger.error(f"Failed to propagate type change: {e}")

        if "province" in update_data and update_data["province"]:
            try:
                await self.article_repo.update_by_event_id(
                    event_id=event_id, province=update_data["province"]
                )
            except Exception as e:
                logger.error(f"Failed to propagate province change: {e}")

        # Propagate location fields
        loc_fields = ["commune", "village", "route", "landmark"]
        loc_updates = {f: update_data[f] for f in loc_fields if f in update_data}
        if loc_updates:
            try:
                await self.article_repo.update_by_event_id(event_id=event_id, **loc_updates)
            except Exception as e:
                logger.error(f"Failed to propagate location updates: {e}")

        # Update last_updated_at
        event.last_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        await self.event_repo.session.commit()
        await self.event_repo.session.refresh(event)

        # Broadcast update
        emit_event_notifications(self.event_repo.session, event.id, is_new=False)

        # Invalidate cache
        cache.delete_match(f"ev_detail_v3_{event_id}*")
        cache.delete_match("ev_v2_*")
        cache.delete_match("stats_*")
        cache.delete_match("timeline_*")
        cache.delete_match("articles_latest_*")
        cache.delete_match("map_*")
        cache.delete_match("heatmap_*")

        return EventOut.model_validate(event).model_dump()

    async def delete_event(
        self,
        event_id: int,
        admin_id: int,
        admin_email: str,
    ) -> bool:
        """
        Delete an event and handle associated articles.

        Args:
            event_id: Event ID
            admin_id: Admin user ID for audit logging
            admin_email: Admin email for audit logging

        Returns:
            True if deleted

        Raises:
            ValueError: If event not found
        """
        from ..repositories.blacklist_repository import BlacklistRepository
        from ..repositories.crowdsourced_report_repository import CrowdsourcedReportRepository
        from ..utils.logging import log_audit
        from ..utils.cache import cache

        event = await self.event_repo.get(event_id)
        if not event:
            raise ValueError("Event not found")

        # Get articles for blacklisting
        articles = await self.article_repo.get_by_event_id(
            event_id=event_id, limit=10000, allowed_statuses=["approved", "pending", "rejected"]
        )

        # Add to blacklist
        blacklist_repo = BlacklistRepository(self.event_repo.session)
        hashes = [a.news_hash for a in articles if a.news_hash]

        if hashes:
            existing_hashes = await blacklist_repo.get_all_hashes()
            existing_set = set(existing_hashes)

            for art in articles:
                if art.news_hash and art.news_hash not in existing_set:
                    await blacklist_repo.create(
                        news_hash=art.news_hash,
                        title=art.title,
                        reason=f"Admin deleted parent event: {event.title}",
                    )
                    existing_set.add(art.news_hash)

        # Mark articles as rejected and unlink
        # First update status, then unlink event_id
        await self.article_repo.update_by_event_id(event_id=event_id, status="rejected")
        # Unlink event_id separately
        from sqlalchemy import update

        stmt = (
            update(Article)
            .filter(Article.event_id == event_id)
            .values(event_id=None)
            .execution_options(synchronize_session="fetch")
        )
        await self.article_repo.session.execute(stmt)

        # Unlink crowdsourced reports
        # Get reports and update them individually
        report_repo = CrowdsourcedReportRepository(self.event_repo.session)
        reports = await report_repo.get_by_event_id(event_id)
        for report in reports:
            await report_repo.update(report.id, event_id=None)

        # Delete event
        await self.event_repo.delete(event_id)
        await self.event_repo.session.commit()

        log_audit("delete_event", admin_id, admin_email, event_id=event_id)

        # Invalidate cache
        cache.delete_match(f"ev_detail_v3_{event_id}*")
        cache.delete_match("ev_v2_*")
        cache.delete_match("stats_*")
        cache.delete_match("articles_latest_*")

        return True

    async def approve_event(
        self,
        event_id: int,
        admin_id: int,
        admin_email: str,
    ) -> dict[str, str]:
        """
        Approve an entire event: clear needs_verification and approve all articles.

        Args:
            event_id: Event ID
            admin_id: Admin user ID for audit logging
            admin_email: Admin email for audit logging

        Returns:
            Success message

        Raises:
            ValueError: If event not found
        """
        from ..utils.logging import log_audit
        from ..utils.cache import cache
        from ..services.event_matcher import emit_event_notifications

        event = await self.event_repo.get(event_id)
        if not event:
            raise ValueError("Event not found")

        # Update event
        await self.event_repo.update(event_id, needs_verification=False, confidence=1.0)

        # Approve all pending articles
        await self.article_repo.update_by_event_id(event_id=event_id, status="approved")

        await self.event_repo.session.commit()

        log_audit("approve_event", admin_id, admin_email, event_id=event_id)

        # Broadcast notifications
        emit_event_notifications(self.event_repo.session, event_id)

        # Invalidate cache
        cache.delete(f"ev_detail_v3_{event_id}_True")
        cache.delete(f"ev_detail_v3_{event_id}_False")
        cache.delete_match("ev_v2_*")
        cache.delete_match("stats_*")
        cache.delete_match("map_*")
        cache.delete_match("heatmap_*")

        return {"ok": True, "message": "Event and its articles approved"}
