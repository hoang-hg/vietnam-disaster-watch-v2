"""Crawler service - Business logic layer for crawler operations."""

import asyncio
import logging
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession

from ..repositories.crawler_status_repository import CrawlerStatusRepository
from ..models import CrawlerStatus
from ..utils.cache import cache

logger = logging.getLogger(__name__)


class CrawlerService:
    """Service for crawler business logic."""

    def __init__(self, repository: CrawlerStatusRepository):
        """
        Initialize crawler service.

        Args:
            repository: CrawlerStatus repository instance
        """
        self.repository = repository

    async def get_all_statuses(self) -> List[CrawlerStatus]:
        """
        Get all crawler statuses.

        Returns:
            List of CrawlerStatus instances
        """
        return await self.repository.get_all()

    async def update_status(
        self,
        source_name: str,
        status: str = "success",
        last_error: str | None = None,
        articles_scanned: int = 0,
        articles_added: int = 0,
        latency_ms: int = 0,
        feed_used: str | None = None,
    ) -> CrawlerStatus:
        """
        Update or create crawler status for a source.

        Args:
            source_name: Name of the crawler source
            status: Status ("success", "error", "warning")
            last_error: Optional error message
            articles_scanned: Number of articles scanned
            articles_added: Number of articles added
            latency_ms: Latency in milliseconds
            feed_used: Feed type used

        Returns:
            Updated or created CrawlerStatus instance
        """
        from datetime import datetime, timezone

        return await self.repository.upsert(
            source_name=source_name,
            status=status,
            last_error=last_error,
            articles_scanned=articles_scanned,
            articles_added=articles_added,
            latency_ms=latency_ms,
            feed_used=feed_used,
            last_run_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )

    async def trigger_crawler(self) -> dict[str, str | bool]:
        """
        Manually trigger a full crawl job with lock safety.

        Returns:
            Dictionary with status and message

        Raises:
            ValueError: If crawler is already running
        """
        # Check lock immediately
        if not cache.acquire_lock("crawl_job_full", timeout=2700):
            raise ValueError(
                "Máy chủ đang thực hiện thu thập dữ liệu (theo lịch hoặc thủ công). "
                "Vui lòng đợi đến khi phiên hiện tại kết thúc."
            )

        # Release lock immediately because process_once will re-acquire it properly
        cache.release_lock("crawl_job_full")

        # Trigger in thread to bypass event loop collision with asyncio.run
        async def run_wrapper():
            try:
                # Import here to avoid circular imports
                from ...tasks.crawler import process_once

                await asyncio.to_thread(process_once)
            except Exception as e:
                logger.error(f"[MANUAL_CRAWL] Failed: {e}")

        asyncio.create_task(run_wrapper())

        return {"ok": True, "message": "Crawler started in background with lock-safety."}

    async def get_status_by_source(self, source_name: str) -> CrawlerStatus | None:
        """
        Get crawler status for a specific source.

        Args:
            source_name: Name of the crawler source

        Returns:
            CrawlerStatus instance or None if not found
        """
        return await self.repository.get_by_source_name(source_name)
