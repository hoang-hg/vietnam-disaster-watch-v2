"""Admin API routes - Admin endpoints."""

import io
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ...core import auth, broadcast
from ...core.database import get_db, sync_engine
from ...core.exceptions import NotFoundError, RateLimitError
from ...models import (
    AiFeedback,
    Article,
    Blacklist,
    CrawlerStatus,
    Event,
    User as UserModel,
)
from ...repositories.article_repository import ArticleRepository
from ...repositories.blacklist_repository import BlacklistRepository
from ...repositories.crawler_status_repository import CrawlerStatusRepository
from ...repositories.event_repository import EventRepository
from ...services.article_service import ArticleService
from ...services.crawler_service import CrawlerService
from ...services.event_service import EventService
from ...utils.cache import cache
from ...utils.logging import log_audit
from ...utils.nlp import strip_accents

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])

# TYPE_MAP for disaster types
TYPE_MAP = {
    "storm": "Bão, ATNĐ",
    "flood": "Lũ lụt",
    "flash_flood": "Lũ quét, Lũ ống",
    "landslide": "Sạt lở",
    "subsidence": "Sụt lún đất",
    "drought": "Hạn hán",
    "salinity": "Xâm nhập mặn",
    "extreme_weather": "Mưa lớn, Lốc, Sét, Mưa Đá",
    "heatwave": "Nắng nóng",
    "cold_surge": "Rét hại, Sương muối",
    "earthquake": "Động đất",
    "tsunami": "Sóng thần",
    "storm_surge": "Nước dâng",
    "wildfire": "Cháy rừng",
    "erosion": "Xói lở",
    "warning_forecast": "Cảnh báo, dự báo",
    "recovery": "Khắc phục hậu quả",
    "community": "Cộng đồng báo cáo",
    "unknown": "Chưa phân loại",
}


def get_article_service(db: AsyncSession = Depends(get_db)) -> ArticleService:
    """Dependency to get ArticleService instance."""
    repository = ArticleRepository(db)
    return ArticleService(repository)


def get_event_service(db: AsyncSession = Depends(get_db)) -> EventService:
    """Dependency to get EventService instance."""
    event_repo = EventRepository(db)
    article_repo = ArticleRepository(db)
    return EventService(event_repo, article_repo)


def get_crawler_service(db: AsyncSession = Depends(get_db)) -> CrawlerService:
    """Dependency to get CrawlerService instance."""
    repository = CrawlerStatusRepository(db)
    return CrawlerService(repository)


def get_blacklist_repository(db: AsyncSession = Depends(get_db)) -> BlacklistRepository:
    """Dependency to get BlacklistRepository instance."""
    return BlacklistRepository(db)


@router.get("/skip-logs")
async def get_skip_logs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    q: Optional[str] = Query(None),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Fetch skipped/dropped articles from log file."""
    logs_dir = Path(__file__).resolve().parents[2] / "logs"
    log_file = logs_dir / "review_potential_disasters.jsonl"

    if not log_file.exists():
        return []

    try:
        with log_file.open("r", encoding="utf-8") as f:
            lines = f.readlines()

        lines.reverse()

        if q:
            q_lower = q.lower()
            filtered_lines = []
            for line in lines:
                try:
                    data = json.loads(line)
                    if (
                        q_lower in data.get("title", "").lower()
                        or q_lower in data.get("url", "").lower()
                    ):
                        filtered_lines.append(line)
                except:
                    continue
            lines = filtered_lines

        start = skip
        end = skip + limit
        sliced_lines = lines[start:end]

        out = []
        for line in sliced_lines:
            try:
                out.append(json.loads(line))
            except Exception:
                continue
        return out
    except Exception as e:
        logger.error(f"Error reading skip logs: {e}")
        return []


@router.post("/label")
async def label_log(payload: dict, admin: UserModel = Depends(auth.get_current_admin)):
    """Label a skipped/accepted item for training/audit."""
    logs_dir = Path(__file__).resolve().parents[2] / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    labels_file = logs_dir / "labels.jsonl"
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "entry": payload,
    }
    try:
        with labels_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}


@router.get("/blacklist")
async def get_blacklist(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Fetch blacklisted article hashes."""
    blacklist_repo = get_blacklist_repository(db)
    # Note: BaseRepository doesn't have order_by support yet, so we use direct query
    from sqlalchemy import desc

    stmt = select(Blacklist).order_by(desc(Blacklist.created_at)).offset(skip).limit(limit)
    result = await db.execute(stmt)
    return list(result.scalars().all())


@router.delete("/blacklist/{news_hash}")
async def delete_from_blacklist(
    news_hash: str,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Remove a hash from the blacklist."""
    blacklist_repo = get_blacklist_repository(db)
    entry = await blacklist_repo.get_by_news_hash(news_hash)
    if not entry:
        raise NotFoundError(message="Blacklist entry not found", details={"news_hash": news_hash})

    await blacklist_repo.delete(entry.id)
    await db.commit()
    log_audit("delete_blacklist", admin.id, admin.email, details={"hash": news_hash})
    return {"ok": True}


@router.post("/alerts")
async def post_alert(payload: dict, admin: UserModel = Depends(auth.get_current_admin)):
    """Receive an alert to be pushed to subscribers."""
    logs_dir = Path(__file__).resolve().parents[2] / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    alerts_file = logs_dir / "alerts.jsonl"
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), "alert": payload}
    try:
        with alerts_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        try:
            broadcast.publish_event_sync({"type": "alert", "alert": payload})
        except Exception:
            pass
    except Exception as e:
        return {"ok": False, "error": str(e)}
    try:
        from ...core.ws import manager

        manager.broadcast_sync({"type": "ALERT", "data": payload})
    except Exception:
        pass

    return {"ok": True}


@router.get("/crawler-status")
async def get_crawler_status(
    service: CrawlerService = Depends(get_crawler_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Get crawler status for all sources."""
    statuses = await service.get_all_statuses()
    return statuses


@router.post("/crawler/run")
async def trigger_crawler(
    service: CrawlerService = Depends(get_crawler_service),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Manually trigger a full crawl job."""
    try:
        result = await service.trigger_crawler()
        return result
    except ValueError as e:
        raise RateLimitError(message=str(e), details={"action": "trigger_crawler"})


@router.post("/system/clear-cache")
async def clear_system_cache(admin: UserModel = Depends(auth.get_current_admin)):
    """Clears all cached API responses."""
    if hasattr(cache, "clear"):
        cache.clear()
    return {"ok": True, "message": "Cache cleared."}


@router.post("/system/restart")
async def restart_system(admin: UserModel = Depends(auth.get_current_admin)):
    """Triggers a backend restart by touching a source file (requires --reload)."""
    main_file = Path(__file__).resolve().parents[2] / "app" / "main.py"
    if main_file.exists():
        with open(main_file, "a") as f:
            f.write("\n")
        log_audit("restart_backend", admin.id, admin.email)
        return {"ok": True, "message": "Backend restart triggered (reloader)."}
    return {"ok": False, "message": "Main file not found, restart failed."}


@router.post("/ai-feedback")
async def submit_ai_feedback(
    payload: dict,
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Submit AI feedback for article classification."""
    article_id = payload.get("article_id")
    corrected_type = payload.get("corrected_type")

    # Use sync session for now (will be migrated later)
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        article = sync_db.query(Article).filter(Article.id == article_id).first()
        if not article:
            raise NotFoundError(message="Article not found", details={"article_id": article_id})

        feedback = AiFeedback(
            article_id=article_id,
            user_id=admin.id,
            original_type=article.disaster_type,
            corrected_type=corrected_type,
            comment=payload.get("comment"),
        )
        sync_db.add(feedback)

        old_type = article.disaster_type
        article.disaster_type = corrected_type

        if article.event_id:
            ev = sync_db.query(Event).filter(Event.id == article.event_id).with_for_update().first()
            if ev:
                from ...utils.nlp import DISASTER_PRIORITY_MAP

                if (
                    DISASTER_PRIORITY_MAP.get(corrected_type, 99)
                    < DISASTER_PRIORITY_MAP.get(ev.disaster_type, 99)
                    or ev.disaster_type == old_type
                ):
                    ev.disaster_type = corrected_type

                cache.delete_match(f"ev_detail_v3_{ev.id}*")
                from ...services.event_matcher import emit_event_notifications

                emit_event_notifications(sync_db, ev.id, is_new=False)

        sync_db.commit()
        log_audit(
            "submit_ai_feedback",
            admin.id,
            admin.email,
            article_id=article_id,
            details={"from": old_type, "to": corrected_type},
        )

        return {"ok": True, "message": "Feedback saved and classification updated."}
    finally:
        sync_db.close()


@router.get("/export/event/{event_id}")
async def export_event_data(
    event_id: int,
    format: str = Query("excel", regex="^(excel|pdf)$"),
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Export event data as Excel or PDF."""
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        ev = sync_db.query(Event).filter(Event.id == event_id).first()
        if not ev:
            raise NotFoundError(message="Event not found", details={"event_id": event_id})

        articles = sync_db.query(Article).filter(Article.event_id == event_id).all()

        data = []
        vn_tz = timezone(timedelta(hours=7))
        for art in articles:
            damage_desc = []
            if art.deaths or art.missing or art.injured:
                damage_desc.append(
                    f"{art.deaths or 0} người chết, {art.missing or 0} mất tích, {art.injured or 0} bị thương."
                )
            if art.damage_billion_vnd:
                damage_desc.append(f"Thiệt hại khoảng {art.damage_billion_vnd} tỷ VNĐ.")
            if art.summary:
                damage_desc.append(art.summary)

            pub_vn = art.published_at.replace(tzinfo=timezone.utc).astimezone(vn_tz)
            evt_vn = (
                (art.event_time or art.published_at).replace(tzinfo=timezone.utc).astimezone(vn_tz)
            )

            row = {
                "Loại hình thiên tai": TYPE_MAP.get(art.disaster_type, art.disaster_type),
                "Thời gian": evt_vn.strftime("%d/%m/%Y"),
                "Ngày đăng tin": pub_vn.strftime("%d/%m/%Y"),
                "Tuyến đường": art.route or "",
                "Vị trí thôn/bản": art.village or "",
                "Xã": art.commune or "",
                "Tỉnh": art.province or "",
                "Nguyên nhân (mưa hay hoạt động nhân sinh)": art.cause or "",
                "Mô tả đặc điểm trượt lở": art.characteristics or "",
                "Mô tả thiệt hại": " ".join(damage_desc),
                "Hình ảnh": art.image_url or "",
                "Nguồn": art.url,
            }
            data.append(row)

        df = pd.DataFrame(data)

        if format == "excel":
            output = io.BytesIO()
            sheet_name = "Chi tiết thiệt hại"
            with pd.ExcelWriter(output, engine="openpyxl") as writer:
                df.to_excel(writer, index=False, sheet_name=sheet_name)
                worksheet = writer.sheets[sheet_name]
                from openpyxl.utils import get_column_letter

                for i, column in enumerate(df.columns):
                    col_data_len = (
                        df[column].astype(str).map(len).max() if not df[column].empty else 0
                    )
                    col_header_len = len(str(column))
                    adjusted_width = min(max(col_data_len, col_header_len) + 3, 60)
                    worksheet.column_dimensions[get_column_letter(i + 1)].width = adjusted_width

            output.seek(0)
            headers = {
                "Content-Disposition": f'attachment; filename="bao-cao-thiet-hai-event-{event_id}.xlsx"'
            }
            return StreamingResponse(
                output,
                headers=headers,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

        elif format == "pdf":
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4, landscape
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

            buffer = io.BytesIO()
            doc = SimpleDocTemplate(buffer, pagesize=landscape(A4))
            elements = []
            styles = getSampleStyleSheet()

            clean_title = strip_accents(ev.title)
            elements.append(Paragraph(f"BAO CAO THIET HAI SU KIEN: {clean_title}", styles["Title"]))
            elements.append(Spacer(1, 12))
            elements.append(
                Paragraph(
                    f"Thoi gian bat dau: {ev.started_at.strftime('%Y-%m-%d')}", styles["Normal"]
                )
            )
            elements.append(
                Paragraph(
                    f"Loai thien tai: {strip_accents(ev.disaster_type)} | Tinh thanh: {strip_accents(ev.province)}",
                    styles["Normal"],
                )
            )
            elements.append(Spacer(1, 20))

            table_data = [
                ["Ngay", "Nguon", "Tieu de", "Tu vong", "Mat tich", "Bi thuong", "Thiet hai"]
            ]
            for art in articles:
                table_data.append(
                    [
                        art.published_at.strftime("%d/%m"),
                        strip_accents(art.source)[:15],
                        strip_accents(art.title)[:50] + "...",
                        str(art.deaths or 0),
                        str(art.missing or 0),
                        str(art.injured or 0),
                        str(art.damage_billion_vnd or 0),
                    ]
                )

            t = Table(table_data, colWidths=[50, 80, 400, 50, 50, 50, 60])
            t.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.grey),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
                        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("BOTTOMPADDING", (0, 0), (-1, 0), 12),
                        ("BACKGROUND", (0, 1), (-1, -1), colors.beige),
                        ("GRID", (0, 0), (-1, -1), 1, colors.black),
                    ]
                )
            )
            elements.append(t)

            doc.build(elements)
            buffer.seek(0)
            headers = {
                "Content-Disposition": f'attachment; filename="bao-cao-thiet-hai-event-{event_id}.pdf"'
            }
            return StreamingResponse(buffer, headers=headers, media_type="application/pdf")
    finally:
        sync_db.close()


@router.get("/export/daily")
async def export_daily_summary(
    date: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Export daily summary as Excel."""
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        vn_tz = timezone(timedelta(hours=7))
        now_utc = datetime.now(timezone.utc)
        now_vn = now_utc.astimezone(vn_tz)

        if not date:
            target_date_vn = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            d = datetime.strptime(date, "%Y-%m-%d")
            target_date_vn = d.replace(tzinfo=vn_tz)

        start_utc = target_date_vn.astimezone(timezone.utc)
        end_utc = start_utc + timedelta(days=1)

        events = (
            sync_db.query(Event)
            .filter(Event.started_at >= start_utc, Event.started_at < end_utc)
            .options(selectinload(Event.articles))
            .all()
        )

        data = []
        for ev in events:
            ref_link = ev.articles[0].url if ev.articles else ""

            data.append(
                {
                    "Ngày": ev.started_at.astimezone(vn_tz).strftime("%d/%m/%Y"),
                    "Loại hình": TYPE_MAP.get(ev.disaster_type, ev.disaster_type),
                    "Tỉnh thành": ev.province,
                    "Xã/Thôn/Tuyến": f"{ev.commune or ''} / {ev.village or ''} / {ev.route or ''}".strip(
                        " /"
                    ),
                    "Nguyên nhân": ev.cause or "Chưa rõ",
                    "Đặc điểm": ev.characteristics or "N/A",
                    "Tử vong": ev.deaths or 0,
                    "Mất tích": ev.missing or 0,
                    "Bị thương": ev.injured or 0,
                    "Thiệt hại (Tỷ VNĐ)": ev.damage_billion_vnd or 0,
                    "Link nguồn": ref_link,
                }
            )

        df = pd.DataFrame(data)
        output = io.BytesIO()
        display_date = target_date_vn.strftime("%d-%m-%Y")
        sheet_name = f"Báo-cáo-{display_date}"
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name=sheet_name)
            worksheet = writer.sheets[sheet_name]
            from openpyxl.utils import get_column_letter

            for i, column in enumerate(df.columns):
                col_data_len = df[column].astype(str).map(len).max() if not df[column].empty else 0
                col_header_len = len(str(column))
                adjusted_width = min(max(col_data_len, col_header_len) + 3, 60)
                worksheet.column_dimensions[get_column_letter(i + 1)].width = adjusted_width

        output.seek(0)
        headers = {
            "Content-Disposition": f'attachment; filename="bao-cao-ngay-{display_date}.xlsx"'
        }
        return StreamingResponse(
            output,
            headers=headers,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    finally:
        sync_db.close()


@router.get("/export/summary")
async def export_events_summary(
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    month: int | None = Query(None),
    year: int | None = Query(None),
    type: str | None = Query(None),
    province: str | None = Query(None),
    q: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    admin: UserModel = Depends(auth.get_current_admin),
):
    """Export events summary as Excel."""
    import calendar
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        vn_tz = timezone(timedelta(hours=7))
        query = sync_db.query(Event).filter(Event.sources_count > 0)

        title_suffix = ""
        if month and year:
            first_day = datetime(year, month, 1, tzinfo=vn_tz)
            last_day_num = calendar.monthrange(year, month)[1]
            last_day = datetime(year, month, last_day_num, 23, 59, 59, tzinfo=vn_tz)
            start_utc = first_day.astimezone(timezone.utc)
            end_utc = last_day.astimezone(timezone.utc)
            query = query.filter(Event.started_at >= start_utc, Event.started_at < end_utc)
            title_suffix = f"_{year}_{month:02d}"
        elif start_date and end_date:
            s_vn = datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=vn_tz)
            e_vn = datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=vn_tz) + timedelta(days=1)
            start_utc = s_vn.astimezone(timezone.utc)
            end_utc = e_vn.astimezone(timezone.utc)
            query = query.filter(Event.started_at >= start_utc, Event.started_at < end_utc)
            title_suffix = f"_{start_date}_to_{end_date}"

        if type:
            query = query.filter(Event.disaster_type == type)
        if province:
            query = query.filter(Event.province == province)
        if q:
            q_clean = strip_accents(q).lower()
            from sqlalchemy import or_

            query = query.filter(
                or_(Event.title.ilike(f"%{q}%"), Event.title.ilike(f"%{q_clean}%"))
            )

        events = query.all()

        data = []
        for ev in events:
            data.append(
                {
                    "ID": ev.id,
                    "Ngày": ev.started_at.astimezone(vn_tz).strftime("%d/%m/%Y"),
                    "Loại hình": TYPE_MAP.get(ev.disaster_type, ev.disaster_type),
                    "Tỉnh thành": ev.province,
                    "Xã": ev.commune or "",
                    "Thôn/Bản": ev.village or "",
                    "Tuyến đường": ev.route or "",
                    "Tử vong": ev.deaths or 0,
                    "Mất tích": ev.missing or 0,
                    "Bị thương": ev.injured or 0,
                    "Thiệt hại (Tỷ VNĐ)": ev.damage_billion_vnd or 0,
                    "Độ tin cậy": ev.confidence,
                    "Số nguồn": ev.sources_count,
                }
            )

        df = pd.DataFrame(data)
        output = io.BytesIO()
        sheet_name = f"Tong-hop{title_suffix}"
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name=sheet_name)
            worksheet = writer.sheets[sheet_name]
            from openpyxl.utils import get_column_letter

            for i, column in enumerate(df.columns):
                col_data_len = df[column].astype(str).map(len).max() if not df[column].empty else 0
                col_header_len = len(str(column))
                adjusted_width = min(max(col_data_len, col_header_len) + 3, 60)
                worksheet.column_dimensions[get_column_letter(i + 1)].width = adjusted_width

        output.seek(0)
        filename = f"tong-hop-su-kien{title_suffix}.xlsx"
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return StreamingResponse(
            output,
            headers=headers,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    finally:
        sync_db.close()
