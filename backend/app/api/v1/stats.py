"""Stats API routes - Statistics endpoints."""

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import case, desc, func, or_, text
from sqlalchemy.ext.asyncio import AsyncSession

from ...core import auth
from ...core.database import engine, get_db
from ...core.sources import DISASTER_GROUPS
from ...models import Article, CrowdsourcedReport, Event, User as UserModel
from ...repositories.event_repository import EventRepository
from ...repositories.article_repository import ArticleRepository
from ...utils.cache import cache
from ...utils.nlp import PROVINCES, strip_accents

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/stats", tags=["stats"])


def get_date_range(hours: int, date: str | None, start_date: str | None, end_date: str | None):
    """Standardizes date range parsing for all stats endpoints (Timezone Adjusted)."""
    vn_tz = timezone(timedelta(hours=7))

    def to_utc_naive(dt_vn_naive: datetime) -> datetime:
        # Treat input naive (from strptime) as VN time, convert to UTC, then strip tz for DB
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


def get_dec18_filter():
    """Returns the SQLAlchemy filter condition for Decision 18."""
    major_hazards = list(DISASTER_GROUPS.keys())
    return or_(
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


def apply_dashboard_filters(query, db):
    """Applies Decision 18 filters directly to a SQLAlchemy query."""
    dec18_filter = get_dec18_filter()
    return (
        query.filter(Event.disaster_type != "unknown")
        .filter(Event.sources_count > 0)
        .filter(dec18_filter)
    )


def get_visibility_filter(query, is_admin: bool):
    """Applies standard visibility rules for non-admin users."""
    if is_admin:
        return query
    return query.filter(
        or_(
            Event.confidence >= 0.8,
            (Event.needs_verification.is_(False)) & (Event.sources_count >= 2),
        )
    )


@router.get("/summary")
async def stats_summary(
    hours: int = Query(24, ge=1, le=720),
    date: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    type: str | None = Query(None),
    province: str | None = Query(None),
    q: str | None = Query(None),
    quick: str | None = Query(None),
    response: Response = None,
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserModel] = Depends(auth.get_current_user_optional),
):
    """Get summary statistics."""
    is_admin = current_user and current_user.role == "admin"
    cache_key = (
        f"stats_{hours}_{date}_{start_date}_{end_date}_{type}_{province}_{q}_{is_admin}_{quick}"
    )
    cached = cache.get(cache_key)
    if cached:
        if response:
            response.headers["Cache-Control"] = "public, max-age=120"
        return cached

    start, end = get_date_range(hours, date, start_date, end_date)

    # Use sync session for complex queries (will be migrated later)
    from ...core.database import sync_engine
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        # 1. Crowdsourced reports count
        community_reports_q = sync_db.query(func.count(CrowdsourcedReport.id)).filter(
            CrowdsourcedReport.status == "approved",
            CrowdsourcedReport.event_id.isnot(None),
            CrowdsourcedReport.created_at >= start,
            CrowdsourcedReport.created_at < end,
        )
        if province:
            community_reports_q = community_reports_q.filter(
                CrowdsourcedReport.province == province
            )
        community_reports_count = community_reports_q.scalar() or 0

        # 2. Articles stats
        art_stats_q = sync_db.query(
            func.count(Article.id),
            func.sum(case((Article.needs_verification.is_(True), 1), else_=0)),
        ).filter(
            Article.published_at >= start, Article.published_at < end, Article.status == "approved"
        )
        if type:
            art_stats_q = art_stats_q.filter(Article.disaster_type == type)
        if province:
            art_stats_q = art_stats_q.filter(Article.province == province)
        if q:
            art_stats_q = art_stats_q.filter(Article.title.ilike(f"%{q}%"))

        art_stats_res = art_stats_q.first()
        total_articles = art_stats_res[0] or 0
        needs_verification_count = art_stats_res[1] or 0

        # 3. Events aggregation
        dec18_filter = get_dec18_filter()

        human_damage_case = case(
            (
                (
                    func.coalesce(Event.deaths, 0)
                    + func.coalesce(Event.missing, 0)
                    + func.coalesce(Event.injured, 0)
                )
                > 0,
                1,
            ),
            else_=0,
        )

        prop_damage_case = case((func.coalesce(Event.damage_billion_vnd, 0) > 0, 1), else_=0)

        columns = [
            func.count(Event.id),
            func.sum(func.coalesce(Event.deaths, 0)),
            func.sum(func.coalesce(Event.missing, 0)),
            func.sum(func.coalesce(Event.injured, 0)),
            func.sum(human_damage_case),
            func.sum(prop_damage_case),
            func.sum(func.coalesce(Event.damage_billion_vnd, 0)),
        ]

        agg_q = sync_db.query(*columns).filter(
            Event.last_updated_at >= start,
            Event.started_at < end,
            Event.disaster_type != "unknown",
            Event.sources_count > 0,
            dec18_filter,
        )
        if type:
            agg_q = agg_q.filter(Event.disaster_type == type)
        if province:
            agg_q = agg_q.filter(Event.province == province)
        if q:
            q_clean = strip_accents(q).lower()
            agg_q = agg_q.filter(
                or_(Event.title.ilike(f"%{q}%"), Event.title.ilike(f"%{q_clean}%"))
            )

        agg_q = get_visibility_filter(agg_q, is_admin)
        agg_result = agg_q.first()

        total_events = agg_result[0] or 0
        total_deaths = agg_result[1] or 0
        total_missing = agg_result[2] or 0
        total_injured = agg_result[3] or 0
        events_with_human_damage = agg_result[4] or 0
        events_with_prop_damage = agg_result[5] or 0
        total_damage_billion_vnd = agg_result[6] or 0

        # 4. Type counts
        type_counts_q = sync_db.query(Event.disaster_type, func.count(Event.id)).filter(
            Event.last_updated_at >= start,
            Event.started_at < end,
            Event.disaster_type != "unknown",
            Event.sources_count > 0,
            dec18_filter,
        )
        if province:
            type_counts_q = type_counts_q.filter(Event.province == province)
        type_counts_q = get_visibility_filter(type_counts_q, is_admin)
        type_counts_q = type_counts_q.group_by(Event.disaster_type)
        type_counts = {row[0]: row[1] for row in type_counts_q.all()}

        # 5. Province counts
        prov_counts_q = sync_db.query(Event.province, func.count(Event.id)).filter(
            Event.last_updated_at >= start,
            Event.started_at < end,
            Event.disaster_type != "unknown",
            Event.sources_count > 0,
            dec18_filter,
        )
        if type:
            prov_counts_q = prov_counts_q.filter(Event.disaster_type == type)
        prov_counts_q = get_visibility_filter(prov_counts_q, is_admin)
        prov_counts_q = (
            prov_counts_q.group_by(Event.province).order_by(desc(func.count(Event.id))).limit(10)
        )
        prov_counts = {row[0]: row[1] for row in prov_counts_q.all()}

        provinces_count_q = sync_db.query(func.count(func.distinct(Event.province))).filter(
            Event.last_updated_at >= start,
            Event.started_at < end,
            Event.disaster_type != "unknown",
            Event.sources_count > 0,
            dec18_filter,
        )
        provinces_count_q = get_visibility_filter(provinces_count_q, is_admin)
        provinces_count = provinces_count_q.scalar() or 0

        res = {
            "window": date or f"{hours}h",
            "events": {
                "total": total_events,
                "with_human_damage": events_with_human_damage,
                "with_property_damage": events_with_prop_damage,
                "by_type": type_counts,
                "by_province": prov_counts,
                "provinces_affected": provinces_count,
            },
            "casualties": {
                "deaths": total_deaths,
                "missing": total_missing,
                "injured": total_injured,
            },
            "damage": {
                "billion_vnd": total_damage_billion_vnd,
            },
            "articles": {
                "total": total_articles,
                "needs_verification": needs_verification_count,
            },
            "community_reports": community_reports_count,
        }

        cache.set(cache_key, res, ttl=300)
        if response:
            response.headers["Cache-Control"] = "public, max-age=120"
        return res
    finally:
        sync_db.close()


@router.get("/timeline")
async def stats_timeline(
    response: Response,
    hours: int = Query(24, ge=1, le=168),
    date: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    type: str | None = Query(None),
    province: str | None = Query(None),
    q: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """Timeline: số sự kiện theo giờ."""
    cache_key = f"timeline_{hours}_{date}_{start_date}_{end_date}_{type}_{province}_{q}"
    cached = cache.get(cache_key)
    if cached:
        response.headers["Cache-Control"] = "public, max-age=180"
        return cached

    start, end = get_date_range(hours, date, start_date, end_date)

    # Use sync session for complex queries
    from ...core.database import sync_engine
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        # Database agnostic hour grouping
        if engine.url.drivername.startswith("postgresql"):
            time_func = func.date_trunc("hour", Event.started_at)
        else:
            time_func = func.strftime("%Y-%m-%d %H:00:00", Event.started_at)

        query = sync_db.query(time_func.label("hour"), func.count(Event.id).label("count")).filter(
            Event.started_at >= start, Event.started_at < end
        )

        if type:
            query = query.filter(Event.disaster_type == type)
        if province:
            query = query.filter(Event.province == province)
        if q:
            q_clean = strip_accents(q).lower()
            query = query.filter(
                or_(Event.title.ilike(f"%{q}%"), Event.title.ilike(f"%{q_clean}%"))
            )

        query = get_visibility_filter(query, False)
        query = query.group_by("hour").order_by("hour")

        results = {
            row[0].strftime("%Y-%m-%d %H:00:00")
            if hasattr(row[0], "strftime")
            else str(row[0]): row[1]
            for row in query.all()
        }

        # Fill gaps
        data = []
        current_dt = start
        while current_dt < end:
            h_str = current_dt.strftime("%Y-%m-%d %H:00:00")
            data.append({"time": h_str, "events": results.get(h_str, 0)})
            current_dt += timedelta(hours=1)

        res = {"window": date or f"{hours}h", "data": data}
        cache.set(cache_key, res, ttl=300)
        response.headers["Cache-Control"] = "public, max-age=300"
        return res
    finally:
        sync_db.close()


@router.get("/heatmap")
async def stats_heatmap(
    hours: int = Query(24, ge=1, le=168),
    date: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserModel] = Depends(auth.get_current_user_optional),
):
    """Heatmap: số sự kiện theo tỉnh"""
    is_admin = current_user and current_user.role == "admin"
    cache_key = f"heatmap_{hours}_{date}_{start_date}_{end_date}_{is_admin}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    start, end = get_date_range(hours, date, start_date, end_date)

    from ...core.database import sync_engine
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        query = sync_db.query(Event.province, func.count(Event.id))
        query = query.filter(Event.last_updated_at >= start, Event.started_at < end)

        query = get_visibility_filter(query, is_admin)
        query = apply_dashboard_filters(query, sync_db)

        query = query.filter(Event.province.in_(PROVINCES))
        query = query.group_by(Event.province)

        result_rows = query.all()

        sorted_data = sorted(
            [{"province": r[0], "events": r[1]} for r in result_rows],
            key=lambda x: x["events"],
            reverse=True,
        )

        res = {"hours": hours, "data": sorted_data}
        cache.set(cache_key, res, ttl=300)
        return res
    finally:
        sync_db.close()


@router.get("/top-risky-province")
async def top_risky_province(
    hours: int = Query(24, ge=1, le=168),
    date: str | None = Query(None),
    start_date: str | None = Query(None),
    end_date: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: Optional[UserModel] = Depends(auth.get_current_user_optional),
):
    """Tỉnh nguy hiểm nhất"""
    is_admin = current_user and current_user.role == "admin"
    start, end = get_date_range(hours, date, start_date, end_date)

    from ...core.database import sync_engine
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=sync_engine)
    sync_db = SessionLocal()
    try:
        query = sync_db.query(
            Event.province,
            func.count(Event.id).label("count"),
            func.max(Event.last_updated_at).label("latest"),
        ).filter(Event.started_at >= start, Event.started_at < end, Event.province != "unknown")

        query = get_visibility_filter(query, is_admin)
        query = apply_dashboard_filters(query, sync_db)

        query = (
            query.group_by(Event.province)
            .order_by(desc(text("count")), desc(text("latest")))
            .limit(1)
        )

        result = query.first()
        if result:
            return {"province": result[0], "events_24h": result[1], "latest_update": result[2]}
        return {"province": "Chưa có", "events_24h": 0, "latest_update": None}
    finally:
        sync_db.close()


@router.get("/sources-health")
async def sources_health():
    """Returns the latest report from the SourceMonitor."""
    logs_dir = Path(__file__).resolve().parents[2] / "logs"
    report_file = logs_dir / "source_status.json"

    try:
        if not report_file.exists():
            backend_dir = Path(__file__).resolve().parents[2]
            report_file = backend_dir / "logs" / "source_status.json"

        if not report_file.exists():
            return {"error": "Report not generated yet."}

        import json

        with report_file.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        return {"error": f"Failed to read report: {str(e)}"}
