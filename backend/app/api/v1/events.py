"""Event API routes - Clean Architecture with Service Layer."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ...core import auth, broadcast
from ...core.config import settings
from ...core.database import get_db
from ...core.exceptions import NotFoundError
from ...models import User as UserModel
from ...repositories.article_repository import ArticleRepository
from ...repositories.event_repository import EventRepository
from ...services.event_service import EventService
from ...schemas import EventDetailOut, EventOut, EventUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/events", tags=["events"])


def get_event_service(db: AsyncSession = Depends(get_db)) -> EventService:
    """Dependency to get EventService instance."""
    event_repo = EventRepository(db)
    article_repo = ArticleRepository(db)
    return EventService(event_repo, article_repo)


@router.get(
    "",
    summary="Get events",
    description="Retrieve list of disaster events with advanced filtering, pagination, and spatial queries. Supports keyset pagination and bounding box filtering.",
    response_description="List of events with metadata (total count, etc.)",
)
async def events(
    request: Request,
    response: Response,
    limit: int = Query(50, ge=1, le=1000, description="Maximum number of events to return"),
    offset: int = Query(0, ge=0, description="Number of events to skip"),
    after_id: int | None = Query(None, description="Keyset pagination - return events after this ID"),
    hours: int | None = Query(None, ge=1, le=720, description="Filter events within last N hours"),
    type: str | None = Query(None, description="Filter by disaster type"),
    province: str | None = Query(None, description="Filter by province"),
    start_date: str | None = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    q: str | None = Query(None, description="Search query string"),
    date: str | None = Query(None, description="Filter by specific date (YYYY-MM-DD)"),
    wrapper: bool = Query(False, description="Wrap response in metadata object"),
    quick: str | None = Query(None, description="Quick filter preset"),
    min_lat: float | None = Query(None, description="Minimum latitude for bounding box"),
    max_lat: float | None = Query(None, description="Maximum latitude for bounding box"),
    min_lon: float | None = Query(None, description="Minimum longitude for bounding box"),
    max_lon: float | None = Query(None, description="Maximum longitude for bounding box"),
    sort: str = Query("impact", description="Sort order: impact, date, confidence"),
    current_user: Optional[UserModel] = Depends(auth.get_current_user_optional),
    service: EventService = Depends(get_event_service),
):
    """
    Get list of events with filtering and pagination.

    Results are cached for 10 seconds (public) or no-cache (admin). Uses EventService for business logic (Clean Architecture).
    """
    is_admin = current_user and current_user.role == "admin"

    from ...utils.cache import cache

    cache_key = f"ev_v2_{limit}_{offset}_{hours}_{type}_{province}_{start_date}_{end_date}_{q}_{date}_{sort}_{is_admin}_{wrapper}_{quick}_{min_lat}_{max_lat}_{min_lon}_{max_lon}"
    cached = cache.get(cache_key)
    if cached:
        response.headers["X-Cache"] = "HIT"
        if is_admin:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        else:
            response.headers["Cache-Control"] = "public, max-age=10"
        return cached

    events_data = await service.get_events(
        is_admin=is_admin,
        limit=limit,
        offset=offset,
        after_id=after_id,
        hours=hours,
        disaster_type=type,
        province=province,
        start_date=start_date,
        end_date=end_date,
        q=q,
        date=date,
        quick=quick,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lon=min_lon,
        max_lon=max_lon,
        sort=sort,
    )

    if wrapper:
        # Need to get total count
        total_count = await service.event_repo.count_with_filters(is_admin=is_admin)
        result = {"items": events_data, "total": total_count}
        cache.set(cache_key, result, ttl=60)
        if is_admin:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        else:
            response.headers["Cache-Control"] = "public, max-age=10"
        return result
    else:
        cache.set(cache_key, events_data, ttl=60)
        if is_admin:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        else:
            response.headers["Cache-Control"] = "public, max-age=10"
        return events_data


@router.get(
    "/{event_id}",
    response_model=EventDetailOut,
    summary="Get event detail",
    description="Retrieve detailed information about a specific event including associated articles, statistics, and metadata.",
    response_description="Event detail with articles and metadata",
)
async def event_detail(
    event_id: int,
    response: Response,
    limit: int = Query(50, ge=1, le=200, description="Maximum number of articles to return"),
    current_user: Optional[UserModel] = Depends(auth.get_current_user_optional),
    service: EventService = Depends(get_event_service),
):
    """
    Get event detail with articles.

    Results are cached for 300 seconds. Uses EventService for business logic (Clean Architecture).
    """
    is_admin = current_user and current_user.role == "admin"

    from ...utils.cache import cache

    cache_key = f"ev_detail_v3_{event_id}_{is_admin}"
    cached = cache.get(cache_key)
    if cached:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60"
        return cached

    event_data = await service.get_event_detail(event_id=event_id, limit=limit, is_admin=is_admin)

    if not event_data:
        raise NotFoundError(
            message="Sự kiện không tồn tại hoặc bạn không có quyền xem.",
            details={"event_id": event_id},
        )

    cache.set(cache_key, event_data, ttl=300)
    response.headers["Cache-Control"] = "public, max-age=60"
    return event_data


@router.get("/share/{event_id}", response_class=HTMLResponse)
async def share_event_page(
    event_id: int,
    service: EventService = Depends(get_event_service),
):
    """
    A minimal HTML page with OpenGraph tags for social crawlers.

    Uses EventService for business logic (Clean Architecture).
    """
    # Get event
    ev = await service.event_repo.get_by_id(event_id)
    if not ev:
        raise NotFoundError(message="Không tìm thấy sự kiện", details={"event_id": event_id})

    # Get top article for image
    from ...services.article_service import ArticleService

    article_service = ArticleService(service.article_repo)
    top_art = await article_service.get_latest_image_by_event(event_id)

    raw_img = ev.image_url or (top_art.image_url if top_art else "")

    if raw_img and raw_img.startswith("http"):
        image_url = raw_img
    elif raw_img and raw_img.startswith("/"):
        image_url = f"{settings.frontend_url}{raw_img}"
    else:
        image_url = (
            "https://cdnjs.cloudflare.com/ajax/libs/tabler-icons/1.13.0/icons/alert-triangle.svg"
        )

    title = f"{ev.title} | Theo dõi thiên tai VDW"
    desc = f"Cảnh báo rủi ro thiên tai tại {ev.province}. Loại: {ev.disaster_type}. Cập nhật tóm tắt thiệt hại và diễn biến mới nhất."
    app_url = f"{settings.frontend_url}/events/{event_id}"

    return f"""
    <!DOCTYPE html>
    <html lang="vi">
    <head>
        <meta charset="UTF-8">
        <title>{title}</title>
        <meta name="description" content="{desc}">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        
        <!-- Open Graph / Facebook / Zalo -->
        <meta property="og:type" content="article">
        <meta property="og:url" content="{app_url}">
        <meta property="og:title" content="{title}">
        <meta property="og:description" content="{desc}">
        <meta property="og:image" content="{image_url}">
        <meta property="og:site_name" content="Viet Disaster Watch">

        <!-- Redirect real users to the React App -->
        <script>
            window.location.href = "{app_url}";
        </script>
        
        <style>
            body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; background: #f8fafc; color: #1e293b; }}
            .container {{ text-align: center; padding: 2rem; max-width: 400px; }}
            .loader {{ border: 3px solid #e2e8f0; border-top: 3px solid #2fa1b3; border-radius: 50%; width: 32px; height: 32px; animation: spin 0.8s linear infinite; margin: 0 auto 1.5rem; }}
            @keyframes spin {{ 0% {{ transform: rotate(0deg); }} 100% {{ transform: rotate(360deg); }} }}
            a {{ color: #2fa1b3; text-decoration: none; font-weight: 600; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="loader"></div>
            <h2 style="font-size: 1.125rem; font-weight: 700; margin-bottom: 0.5rem;">Đang kết nối...</h2>
            <p style="font-size: 0.875rem; color: #64748b;">Hệ thống đang chuyển hướng bạn đến báo cáo chi tiết về rủi ro thiên tai.</p>
            <p style="font-size: 0.75rem; margin-top: 2rem; color: #94a3b8;">
                Nếu trang không tự chuyển, <a href="{app_url}">nhấn vào đây</a>.
            </p>
        </div>
    </body>
    </html>
    """


@router.put(
    "/{event_id}",
    response_model=EventOut,
    summary="Update event",
    description="Update event details. Changes are propagated to associated articles. Admin only.",
    response_description="Updated event information",
)
async def update_event(
    event_id: int,
    payload: EventUpdate,
    service: EventService = Depends(get_event_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Update event details (admin only)."""
    update_data = payload.model_dump(exclude_unset=True)
    result = await service.update_event(
        event_id=event_id, update_data=update_data, admin_id=admin.id, admin_email=admin.email
    )
    return result


@router.delete(
    "/{event_id}",
    status_code=204,
    summary="Delete event",
    description="Permanently delete an event and mark associated articles as rejected. Admin only.",
    response_description="No content on success",
)
async def delete_event(
    event_id: int,
    service: EventService = Depends(get_event_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Delete an event (admin only)."""
    deleted = await service.delete_event(
        event_id=event_id, admin_id=admin.id, admin_email=admin.email
    )
    if not deleted:
        raise NotFoundError(message="Event not found", details={"event_id": event_id})
    return


@router.post(
    "/{event_id}/approve",
    summary="Approve event",
    description="Approve an entire event and all its associated articles. Admin only.",
    response_description="Success message",
)
async def approve_event(
    event_id: int,
    service: EventService = Depends(get_event_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Approve an entire event (admin only)."""
    result = await service.approve_event(
        event_id=event_id, admin_id=admin.id, admin_email=admin.email
    )
    return result


@router.get("/stream")
async def stream_events(request: Request):
    """Server-Sent Events endpoint streaming new events as they are published."""
    q = broadcast.subscribe()
    return StreamingResponse(broadcast.event_generator(q, request), media_type="text/event-stream")
