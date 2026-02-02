"""User API routes - Clean Architecture with Service Layer."""

from datetime import datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import func, select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
import io
import pandas as pd

from ...core import auth
from ...core.database import get_db
from ...core.exceptions import NotFoundError, ValidationError
from ...middleware.limiter import limiter
from ...models import (
    User as UserModel,
    CrowdsourcedReport,
    Event,
    EventFollow,
    Notification,
    RescueHotline,
    Article,
)
from ...repositories.article_repository import ArticleRepository
from ...repositories.user_repository import UserRepository
from ...services.user_service import UserService
from ...schemas import (
    CrowdsourcedReportOut,
    CrowdsourcedReportCreate,
    EventOut,
    NotificationOut,
    RescueHotlineOut,
    RescueHotlineCreate,
    RescueHotlineUpdate,
)
from ...utils.logging import log_audit
from .stats import get_date_range

router = APIRouter(prefix="/api/user", tags=["user"])


def get_user_service(db: AsyncSession = Depends(get_db)) -> UserService:
    """Dependency to get UserService instance."""
    user_repo = UserRepository(db)
    return UserService(user_repo, db)


# Crowdsourcing
@router.post("/crowdsource/submit", response_model=CrowdsourcedReportOut)
@limiter.limit("5/minute")
async def submit_report(
    request: Request,  # Rate limiter needs request object in arguments
    report: CrowdsourcedReportCreate,
    service: UserService = Depends(get_user_service),
    current_user: UserModel | None = Depends(auth.get_current_user_optional),
):
    """
    Submit a crowdsource report.

    Uses UserService for business logic (Clean Architecture).
    """
    db_report = await service.submit_crowdsource_report(
        report_data=report,
        user_id=current_user.id if current_user else None,
    )
    return db_report


@router.get("/crowdsource/approved", response_model=List[CrowdsourcedReportOut])
async def get_approved_reports(
    min_lat: float | None = Query(None),
    max_lat: float | None = Query(None),
    min_lon: float | None = Query(None),
    max_lon: float | None = Query(None),
    service: UserService = Depends(get_user_service),
):
    """
    Get approved crowdsource reports.

    Uses UserService for business logic (Clean Architecture).
    """
    return await service.get_approved_reports(
        min_lat=min_lat,
        max_lat=max_lat,
        min_lon=min_lon,
        max_lon=max_lon,
    )


# Event Following
@router.post("/events/{event_id}/follow")
async def toggle_follow_event(
    event_id: int,
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Toggle follow status for an event.

    Uses UserService for business logic (Clean Architecture).
    """
    try:
        return await service.toggle_event_follow(
            user_id=current_user.id,
            event_id=event_id,
        )
    except ValueError as e:
        raise NotFoundError(message=str(e))


@router.get("/events/followed", response_model=List[EventOut])
async def get_followed_events(
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Get events followed by current user.

    Uses UserService for business logic (Clean Architecture).
    """
    return await service.get_followed_events(user_id=current_user.id)


@router.get("/events/{event_id}/is-following")
async def check_is_following(
    event_id: int,
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Check if user is following an event.

    Uses UserService for business logic (Clean Architecture).
    """
    is_following = await service.is_following_event(
        user_id=current_user.id,
        event_id=event_id,
    )
    return {"is_following": is_following}


# Notifications
@router.get("/notifications", response_model=List[NotificationOut])
async def get_notifications(
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Get user notifications.

    Uses UserService for business logic (Clean Architecture).
    """
    return await service.get_notifications(user_id=current_user.id)


from fastapi.responses import JSONResponse


@router.get("/notifications/unread-count")
async def get_unread_count(
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Get count of unread notifications.

    Uses UserService for business logic (Clean Architecture).
    """
    count = await service.get_unread_count(user_id=current_user.id)
    # Explicitly set charset=utf-8 to satisfy strict linters/browsers
    return JSONResponse(content={"count": count}, media_type="application/json; charset=utf-8")


@router.patch("/notifications/{notif_id}/read")
async def mark_notification_read(
    notif_id: int,
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Mark a notification as read.

    Uses UserService for business logic (Clean Architecture).
    """
    success = await service.mark_notification_read(
        user_id=current_user.id,
        notification_id=notif_id,
    )
    if not success:
        raise NotFoundError(message="Notification not found", details={"notification_id": notif_id})
    return {"ok": True}


@router.patch("/notifications/read-all")
async def mark_all_notifications_read(
    service: UserService = Depends(get_user_service),
    current_user: UserModel = Depends(auth.get_current_user),
):
    """
    Mark all notifications as read.

    Uses UserService for business logic (Clean Architecture).
    """
    await service.mark_all_notifications_read(user_id=current_user.id)
    return {"ok": True}


# Admin Endpoints for Crowdsourcing
@router.get("/admin/crowdsource/pending", response_model=List[CrowdsourcedReportOut])
async def get_pending_reports(
    start_date: str | None = None,
    end_date: str | None = None,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    stmt = select(CrowdsourcedReport).filter(CrowdsourcedReport.status == "pending")
    if start_date or end_date:
        d_start, d_end = get_date_range(0, None, start_date, end_date)
        stmt = stmt.filter(
            CrowdsourcedReport.created_at >= d_start, CrowdsourcedReport.created_at < d_end
        )

    stmt = stmt.order_by(CrowdsourcedReport.created_at.asc())
    result = await db.execute(stmt)
    return result.scalars().all()


@router.patch("/admin/crowdsource/{report_id}/approve")
async def approve_report(
    report_id: int,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    result = await db.execute(select(CrowdsourcedReport).filter(CrowdsourcedReport.id == report_id))
    report = result.scalar_one_or_none()
    if not report:
        raise NotFoundError(message="Report not found", details={"report_id": report_id})

    report.status = "approved"

    # Notify user if registered
    if report.user_id:
        notif = Notification(
            user_id=report.user_id,
            type="report_approved",
            title="Đóng góp đã được duyệt",
            message=f"Thông tin tại {report.province or 'hiện trường'} của bạn đã được Admin duyệt và hiển thị trên bản đồ.",
            link="/map",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.add(notif)

    # [FEATURE] Auto-convert approved report to an Event
    if not report.event_id:
        # Generate a unique key
        event_key = f"community_{report.id}_{int(report.created_at.timestamp())}"

        # Determine title
        evt_title = f"Tin báo cộng đồng: {report.description[:60]}"
        if len(report.description) > 60:
            evt_title += "..."

        new_event = Event(
            key=event_key,
            title=evt_title,
            disaster_type="community",
            province=report.province or "Toàn quốc",
            started_at=report.created_at.replace(tzinfo=None)
            if report.created_at and report.created_at.tzinfo
            else report.created_at,
            last_updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            lat=report.lat,
            lon=report.lon,
            confidence=1.0,  # Admin approved
            sources_count=1,
            needs_verification=False,
            image_url=report.image_url,
            details={
                "source": "community",
                "reporter_name": report.name,  # Corrected mapping from model.name
                "full_description": report.description,
            },
        )
        db.add(new_event)
        await db.flush()  # Generate ID
        report.event_id = new_event.id

        # [NEW] Create a "shadow article" so the event has content in the list
        report_art = Article(
            source="Cộng đồng",
            domain="community",
            title=evt_title,
            url="/rescue",  # Link to rescue/community section
            published_at=report.created_at.replace(tzinfo=None)
            if report.created_at and report.created_at.tzinfo
            else report.created_at,
            disaster_type="community",
            province=report.province or "Toàn quốc",
            summary=report.description,
            event_id=new_event.id,
            status="approved",
            image_url=report.image_url,
        )
        db.add(report_art)

    await db.commit()

    log_audit(
        "approve_report",
        admin.id,
        admin.email,
        details={"report_id": report_id, "description": report.description},
    )

    # [OPTIMIZATION] Real-time broadcast for Community Event
    # Must run AFTER commit so background threads can see the data
    try:
        from ...services.event_matcher import emit_event_notifications

        if report.event_id:
            await emit_event_notifications(db, report.event_id, is_new=True)
    except Exception:
        pass

    from ...utils.cache import cache

    cache.delete_match("stats_*")
    cache.delete_match("map_*")
    cache.delete_match("heatmap_*")
    cache.delete_match("ev_v2_*")
    return {"ok": True}


@router.patch("/admin/crowdsource/{report_id}/reject")
async def reject_report(
    report_id: int,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    result = await db.execute(select(CrowdsourcedReport).filter(CrowdsourcedReport.id == report_id))
    report = result.scalar_one_or_none()
    if not report:
        raise NotFoundError(message="Report not found", details={"report_id": report_id})

    if report.event_id:
        # If linked to an event, delete the event which recursively rejects the report
        ev_result = await db.execute(select(Event).filter(Event.id == report.event_id))
        ev = ev_result.scalar_one_or_none()
        if ev:
            from ...repositories.event_repository import EventRepository
            from ...services.event_service import EventService

            event_repo = EventRepository(db)
            article_repo = ArticleRepository(db)
            event_service = EventService(event_repo, article_repo)
            await event_service.delete_event(
                event_id=ev.id, admin_id=admin.id, admin_email=admin.email
            )
            # [FIX] Clear event_id so if we re-approve, it creates a new event
            report.status = "rejected"
            report.event_id = None
            await db.commit()
            return {"ok": True, "message": "Report rejected and associated event deleted."}

    report.status = "rejected"
    report.event_id = None  # Ensure clean state
    await db.commit()

    log_audit("reject_report", admin.id, admin.email, details={"report_id": report_id})

    from ...utils.cache import cache

    cache.delete_match("stats_*")
    return {"ok": True}


@router.get("/admin/crowdsource/export")
async def export_crowdsource_reports(
    start_date: str | None = None,
    end_date: str | None = None,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    import io

    from fastapi.responses import StreamingResponse
    import pandas as pd

    stmt = select(CrowdsourcedReport)
    if start_date or end_date:
        d_start, d_end = get_date_range(0, None, start_date, end_date)
        stmt = stmt.filter(
            CrowdsourcedReport.created_at >= d_start, CrowdsourcedReport.created_at < d_end
        )

    stmt = stmt.order_by(CrowdsourcedReport.created_at.desc())
    result = await db.execute(stmt)
    reports = result.scalars().all()

    STATUS_MAP = {"pending": "Chờ duyệt", "approved": "Đã duyệt", "rejected": "Từ chối"}

    data = []
    for r in reports:
        data.append(
            {
                "ID": r.id,
                "Người gửi": r.name or "Khách",
                "SĐT": r.phone or "",
                "Tỉnh": r.province,
                "Địa chỉ": r.address or "",
                "Mô tả": r.description,
                "Tọa độ": f"{r.lat}, {r.lon}" if r.lat and r.lon else "",
                "Thời gian": r.created_at.replace(tzinfo=timezone.utc)
                .astimezone(timezone(timedelta(hours=7)))
                .strftime("%H:%M:%S %d/%m/%Y")
                if r.created_at
                else "",
                "Trạng thái": STATUS_MAP.get(r.status, r.status),
            }
        )

    df = pd.DataFrame(data)
    output = io.BytesIO()
    sheet_name = "Báo cáo hiện trường"
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name)
        # [OPTIMIZATION] Auto-adjust column widths
        worksheet = writer.sheets[sheet_name]
        from openpyxl.utils import get_column_letter

        for i, column in enumerate(df.columns):
            col_data_len = df[column].astype(str).map(len).max() if not df[column].empty else 0
            col_header_len = len(str(column))
            adjusted_width = min(max(col_data_len, col_header_len) + 3, 60)
            worksheet.column_dimensions[get_column_letter(i + 1)].width = adjusted_width

    output.seek(0)

    headers = {"Content-Disposition": 'attachment; filename="bao-cao-hien-truong.xlsx"'}
    return StreamingResponse(
        output,
        headers=headers,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/rescue/hotlines", response_model=List[RescueHotlineOut])
async def get_rescue_hotlines(
    limit: int = 1000,
    province: str | None = None,
    q: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(RescueHotline)
    if province and province != "Toàn quốc":
        # [FIX] Always include "Toàn quốc" so National Hotlines don't disappear in Frontend
        stmt = stmt.filter(
            or_(RescueHotline.province == province, RescueHotline.province == "Toàn quốc")
        )

    if q:
        search_filter = f"%{q}%"
        stmt = stmt.filter(
            or_(
                RescueHotline.agency.ilike(search_filter),
                RescueHotline.phone.ilike(search_filter),
                RescueHotline.address.ilike(search_filter),
                RescueHotline.province.ilike(search_filter),
            )
        )

    stmt = stmt.order_by(RescueHotline.province.asc(), RescueHotline.agency.asc()).limit(limit)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.post("/admin/rescue", response_model=RescueHotlineOut)
async def create_rescue_hotline(
    payload: RescueHotlineCreate,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    hotline = RescueHotline(**payload.model_dump())
    db.add(hotline)
    await db.commit()
    await db.refresh(hotline)
    return hotline


@router.put("/admin/rescue/{hotline_id}", response_model=RescueHotlineOut)
async def update_rescue_hotline(
    hotline_id: int,
    payload: RescueHotlineUpdate,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    result = await db.execute(select(RescueHotline).filter(RescueHotline.id == hotline_id))
    hotline = result.scalar_one_or_none()
    if not hotline:
        raise NotFoundError(message="Hotline not found", details={"hotline_id": hotline_id})

    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(hotline, k, v)

    await db.commit()
    await db.refresh(hotline)
    return hotline


@router.delete("/admin/rescue/{hotline_id}", status_code=204)
async def delete_rescue_hotline(
    hotline_id: int,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    result = await db.execute(select(RescueHotline).filter(RescueHotline.id == hotline_id))
    hotline = result.scalar_one_or_none()
    if not hotline:
        raise NotFoundError(message="Hotline not found", details={"hotline_id": hotline_id})

    await db.delete(hotline)
    await db.commit()
    return
