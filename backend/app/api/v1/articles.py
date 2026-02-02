"""Article API routes - Clean Architecture with Service Layer."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ...core import auth
from ...core.database import get_db
from ...core.exceptions import NotFoundError
from ...repositories.article_repository import ArticleRepository
from ...services.article_service import ArticleService
from ...models import User as UserModel

router = APIRouter(prefix="/api/articles", tags=["articles"])


def get_article_service(db: AsyncSession = Depends(get_db)) -> ArticleService:
    """Dependency to get ArticleService instance."""
    repository = ArticleRepository(db)
    return ArticleService(repository)


@router.get(
    "/latest",
    summary="Get latest articles",
    description="Retrieve latest approved articles with optional filtering by disaster type, province, and search query. Supports keyset pagination for better performance.",
    response_description="List of approved articles ordered by published_at descending",
)
async def latest_articles(
    limit: int = Query(50, ge=1, le=200, description="Maximum number of articles to return"),
    type: str | None = Query(None, description="Filter by disaster type"),
    province: str | None = Query(None, description="Filter by province"),
    exclude_unknown: bool = Query(False, description="Exclude articles with unknown province/disaster_type"),
    after_id: int | None = Query(None, description="Keyset pagination - return articles after this ID"),
    q: str | None = Query(None, description="Search query string"),
    service: ArticleService = Depends(get_article_service),
):
    """
    Get latest approved articles with optional filtering.

    Results are cached for 120 seconds. Uses ArticleService for business logic (Clean Architecture).
    """
    articles = await service.get_latest_articles(
        limit=limit,
        disaster_type=type,
        province=province,
        exclude_unknown=exclude_unknown,
        after_id=after_id,
        q=q,
    )
    return articles


@router.get(
    "/pending",
    summary="Get pending articles",
    description="Retrieve articles pending moderation. Admin only.",
    response_description="List of pending articles ordered by published_at descending",
)
async def get_pending_articles(
    skip: int = Query(0, ge=0, description="Number of articles to skip"),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of articles to return"),
    q: str | None = Query(None, description="Search query string"),
    service: ArticleService = Depends(get_article_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Get pending articles for moderation (admin only)."""
    articles = await service.get_pending_articles(skip=skip, limit=limit, q=q)
    return articles


@router.get(
    "/rejected",
    summary="Get rejected articles",
    description="Retrieve articles that were rejected. Admin only.",
    response_description="List of rejected articles ordered by moderated_at descending",
)
async def get_rejected_articles(
    skip: int = Query(0, ge=0, description="Number of articles to skip"),
    limit: int = Query(50, ge=1, le=200, description="Maximum number of articles to return"),
    q: str | None = Query(None, description="Search query string"),
    service: ArticleService = Depends(get_article_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Get rejected articles (admin only)."""
    articles = await service.get_rejected_articles(skip=skip, limit=limit, q=q)
    return articles


@router.post(
    "/{article_id}/approve",
    summary="Approve article",
    description="Approve a pending article and integrate it into events. Admin only.",
    response_description="Success message",
)
async def approve_article(
    article_id: int,
    service: ArticleService = Depends(get_article_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Approve a pending article (admin only)."""
    result = await service.approve_article(
        article_id=article_id, admin_id=admin.id, admin_email=admin.email
    )
    return result


@router.post(
    "/{article_id}/reject",
    summary="Reject article",
    description="Reject an article and add its hash to blacklist to prevent re-crawling. Admin only.",
    response_description="Success message",
)
async def reject_article(
    article_id: int,
    service: ArticleService = Depends(get_article_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Reject an article (admin only)."""
    result = await service.reject_article(
        article_id=article_id, admin_id=admin.id, admin_email=admin.email
    )
    return result


@router.post(
    "/{article_id}/unreject",
    summary="Unreject article",
    description="Restore a rejected article to pending status and remove from blacklist. Admin only.",
    response_description="Success message",
)
async def unreject_article(
    article_id: int,
    service: ArticleService = Depends(get_article_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Restore a rejected article to pending (admin only)."""
    result = await service.unreject_article(
        article_id=article_id, admin_id=admin.id, admin_email=admin.email
    )
    return result


@router.delete(
    "/{article_id}",
    status_code=204,
    summary="Delete article",
    description="Permanently delete an article. Admin only.",
    response_description="No content on success",
)
async def delete_article(
    article_id: int,
    service: ArticleService = Depends(get_article_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """
    Delete an article (admin only).

    Uses ArticleService for business logic (Clean Architecture).
    """
    deleted = await service.delete_article(article_id)

    if not deleted:
        raise NotFoundError(message="Article not found", details={"article_id": article_id})

    return
