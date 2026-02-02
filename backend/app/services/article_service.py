"""Article service - Business logic layer for articles."""

from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from ..repositories.article_repository import ArticleRepository
from ..schemas import ArticleOut
from ..utils.cache import cache
from ..models import Article


class ArticleService:
    """Service for article business logic."""

    def __init__(self, repository: ArticleRepository):
        """
        Initialize article service.

        Args:
            repository: Article repository instance
        """
        self.repository = repository

    async def get_latest_articles(
        self,
        limit: int = 50,
        disaster_type: Optional[str] = None,
        province: Optional[str] = None,
        exclude_unknown: bool = False,
        after_id: Optional[int] = None,
        q: Optional[str] = None,
    ) -> List[ArticleOut]:
        """
        Get latest approved articles with caching.

        Args:
            limit: Maximum number of articles to return (default: 50)
            disaster_type: Filter by disaster type (optional)
            province: Filter by province (optional)
            exclude_unknown: Exclude articles with unknown province/disaster_type
            after_id: Keyset pagination - return articles after this ID
            q: Search query string (optional)

        Returns:
            List of ArticleOut schemas ordered by published_at descending

        Note:
            Results are cached for performance. Cache key includes all filter parameters.
        """
        cache_key = (
            f"articles_latest_{limit}_{disaster_type}_{province}_{exclude_unknown}_{after_id}_{q}"
        )
        cached = cache.get(cache_key)
        if cached:
            # Return cached serialized data
            return cached

        articles = await self.repository.get_latest(
            limit=limit,
            disaster_type=disaster_type,
            province=province,
            exclude_unknown=exclude_unknown,
            after_id=after_id,
            q=q,
        )

        # Convert to ArticleOut schemas
        article_outs = [ArticleOut.model_validate(a) for a in articles]

        # Serialize to dicts before caching
        serialized = [a.model_dump() for a in article_outs]
        cache.set(cache_key, serialized, ttl=120)

        return article_outs

    async def delete_article(self, article_id: int) -> bool:
        """
        Delete an article.

        Args:
            article_id: ID of article to delete

        Returns:
            True if deleted, False if not found
        """
        deleted = await self.repository.delete(article_id)

        if deleted:
            # Invalidate caches
            cache.delete_match("articles_*")
            cache.delete_match("ev_v2_*")

        return deleted

    async def get_articles_by_event(
        self, event_id: int, limit: int = 50, is_admin: bool = False
    ) -> List[ArticleOut]:
        """
        Get articles for an event.

        Args:
            event_id: Event ID
            limit: Maximum number of articles
            is_admin: Whether user is admin (affects allowed statuses)
        """
        allowed_statuses = ["approved", "pending"] if is_admin else ["approved"]

        articles = await self.repository.get_by_event_id(
            event_id=event_id, limit=limit, allowed_statuses=allowed_statuses
        )

        return [ArticleOut.model_validate(a) for a in articles]

    async def count_articles_by_event(self, event_id: int, is_admin: bool = False) -> int:
        """
        Count articles for an event.

        Args:
            event_id: Event ID
            is_admin: Whether user is admin (affects allowed statuses)

        Returns:
            Number of articles for the event
        """
        allowed_statuses = ["approved", "pending"] if is_admin else ["approved"]
        return await self.repository.count_by_event_id(
            event_id=event_id, allowed_statuses=allowed_statuses
        )

    async def count_sources_by_event(self, event_id: int) -> int:
        """
        Count distinct sources for articles in an event.

        Args:
            event_id: Event ID

        Returns:
            Number of distinct sources
        """
        return await self.repository.count_sources_by_event_id(event_id)

    async def get_latest_image_by_event(self, event_id: int) -> Optional[ArticleOut]:
        """
        Get latest article with image for an event.

        Args:
            event_id: Event ID

        Returns:
            ArticleOut with image URL, or None if not found
        """
        article = await self.repository.get_latest_image_by_event_id(event_id)
        if article:
            return ArticleOut.model_validate(article)
        return None

    async def get_pending_articles(
        self,
        skip: int = 0,
        limit: int = 50,
        q: Optional[str] = None,
    ) -> List[ArticleOut]:
        """
        Get pending articles for moderation.

        Args:
            skip: Number of articles to skip (pagination)
            limit: Maximum number of articles to return
            q: Search query string (optional)

        Returns:
            List of pending ArticleOut schemas
        """
        from sqlalchemy import select, or_
        from ..utils.nlp import strip_accents

        stmt = select(Article).filter(Article.status == "pending")

        if q:
            q_clean = strip_accents(q).lower()
            stmt = stmt.filter(
                or_(Article.title.ilike(f"%{q}%"), Article.title.ilike(f"%{q_clean}%"))
            )

        stmt = stmt.order_by(Article.published_at.desc()).offset(skip).limit(limit)
        result = await self.repository.session.execute(stmt)
        articles = list(result.scalars().all())

        return [ArticleOut.model_validate(a) for a in articles]

    async def get_rejected_articles(
        self,
        skip: int = 0,
        limit: int = 50,
        q: Optional[str] = None,
    ) -> List[ArticleOut]:
        """
        Get rejected articles.

        Args:
            skip: Number of articles to skip (pagination)
            limit: Maximum number of articles to return
            q: Search query string (optional)

        Returns:
            List of rejected ArticleOut schemas ordered by moderated_at descending
        """
        from sqlalchemy import select, or_
        from ..utils.nlp import strip_accents

        stmt = select(Article).filter(Article.status == "rejected")

        if q:
            q_clean = strip_accents(q).lower()
            stmt = stmt.filter(
                or_(Article.title.ilike(f"%{q}%"), Article.title.ilike(f"%{q_clean}%"))
            )

        stmt = stmt.order_by(Article.moderated_at.desc()).offset(skip).limit(limit)
        result = await self.repository.session.execute(stmt)
        articles = list(result.scalars().all())

        return [ArticleOut.model_validate(a) for a in articles]

    async def approve_article(
        self,
        article_id: int,
        admin_id: int,
        admin_email: str,
    ) -> dict[str, str]:
        """
        Approve a pending article and integrate it into events.

        Args:
            article_id: Article ID
            admin_id: Admin user ID
            admin_email: Admin email

        Returns:
            Success message

        Raises:
            ValueError: If article not found
        """
        from datetime import datetime, timezone
        from ..utils.logging import log_audit
        from ..utils.cache import cache
        from ..services.event_matcher import upsert_event_for_article, emit_event_notifications

        article = await self.repository.get(article_id)
        if not article:
            raise ValueError("Article not found")

        # Update article status
        await self.repository.update(
            article_id,
            status="approved",
            moderated_by=admin_id,
            moderated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )

        # Update events (sync call for now, will be async later)
        # Note: This uses sync session temporarily
        from ..core.database import sync_engine
        from sqlalchemy.orm import sessionmaker

        SessionLocal = sessionmaker(bind=sync_engine)
        sync_db = SessionLocal()
        try:
            sync_article = sync_db.query(Article).filter(Article.id == article_id).first()
            ev, is_new = upsert_event_for_article(sync_db, sync_article)
            sync_db.commit()

            log_audit(
                "approve_article", admin_id, admin_email, event_id=ev.id, article_id=article_id
            )

            # Emit notifications
            emit_event_notifications(sync_db, ev.id, is_new=is_new)
        finally:
            sync_db.close()

        await self.repository.session.commit()

        # Invalidate cache
        if article.event_id:
            cache.delete(f"ev_detail_v3_{article.event_id}_True")
            cache.delete(f"ev_detail_v3_{article.event_id}_False")

        cache.delete_match("ev_v2_*")
        cache.delete_match("stats_*")
        cache.delete_match("articles_latest_*")
        cache.delete_match("map_*")
        cache.delete_match("heatmap_*")

        return {"ok": True, "message": "Article approved and event updated"}

    async def reject_article(
        self,
        article_id: int,
        admin_id: int,
        admin_email: str,
        reason: str = "Manual rejection via Admin UI",
    ) -> dict[str, str]:
        """
        Reject an article and add its hash to blacklist.

        Args:
            article_id: Article ID
            admin_id: Admin user ID
            admin_email: Admin email
            reason: Rejection reason

        Returns:
            Success message

        Raises:
            ValueError: If article not found
        """
        from datetime import datetime, timezone
        from ..repositories.blacklist_repository import BlacklistRepository
        from ..utils.logging import log_audit
        from ..utils.cache import cache
        from ..services.event_matcher import emit_event_notifications

        article = await self.repository.get(article_id)
        if not article:
            raise ValueError("Article not found")

        # Add to blacklist if has hash
        if article.news_hash:
            blacklist_repo = BlacklistRepository(self.repository.session)
            existing = await blacklist_repo.get_by_news_hash(article.news_hash)
            if not existing:
                await blacklist_repo.create(
                    news_hash=article.news_hash, title=article.title, reason=reason
                )

        # Update article status
        old_event_id = article.event_id
        await self.repository.update(
            article_id,
            status="rejected",
            moderated_by=admin_id,
            moderated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            event_id=None,
        )

        await self.repository.session.commit()

        log_audit("reject_article", admin_id, admin_email, article_id=article_id)

        # Update event if exists
        if old_event_id:
            # Sync call for event matching
            from ..core.database import sync_engine
            from sqlalchemy.orm import sessionmaker

            SessionLocal = sessionmaker(bind=sync_engine)
            sync_db = SessionLocal()
            try:
                emit_event_notifications(sync_db, old_event_id, is_new=False)
            finally:
                sync_db.close()

        # Invalidate cache
        cache.delete_match("ev_v2_*")
        cache.delete_match("stats_*")
        cache.delete_match("articles_latest_*")
        cache.delete_match("map_*")

        return {"ok": True, "message": "Article rejected and event updated"}

    async def unreject_article(
        self,
        article_id: int,
        admin_id: int,
        admin_email: str,
    ) -> dict[str, str]:
        """
        Restore a rejected article to pending status.

        Args:
            article_id: Article ID
            admin_id: Admin user ID
            admin_email: Admin email

        Returns:
            Success message

        Raises:
            ValueError: If article not found
        """
        from ..repositories.blacklist_repository import BlacklistRepository
        from ..utils.logging import log_audit
        from ..utils.cache import cache

        article = await self.repository.get(article_id)
        if not article:
            raise ValueError("Article not found")

        # Update status
        await self.repository.update(article_id, status="pending")

        # Remove from blacklist if exists
        if article.news_hash:
            blacklist_repo = BlacklistRepository(self.repository.session)
            blacklist_entry = await blacklist_repo.get_by_news_hash(article.news_hash)
            if blacklist_entry:
                await blacklist_repo.delete(blacklist_entry.id)

        await self.repository.session.commit()

        log_audit("unreject_article", admin_id, admin_email, article_id=article_id)

        # Invalidate cache
        cache.delete_match("articles_latest_*")

        return {"ok": True, "message": "Article restored to pending status."}
