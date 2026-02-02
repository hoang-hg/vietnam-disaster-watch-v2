import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
import logging
import sys
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.websockets import WebSocket
import pytz
from sqlalchemy import inspect, text

# Setup structured logging BEFORE creating logger
from .utils.structured_logging import setup_logging
from .core.config import settings

# Determine log file path
log_file_path = None
if settings.enable_file_logging:
    if settings.log_file:
        log_file_path = Path(settings.log_file)
        if not log_file_path.is_absolute():
            log_file_path = Path(__file__).resolve().parent.parent / log_file_path
    else:
        # Default log file location
        logs_dir = Path(__file__).resolve().parent.parent / "logs"
        log_file_path = logs_dir / "app.log"

# Setup logging
setup_logging(
    log_level=settings.log_level,
    log_file=log_file_path,
    use_json=settings.use_json_logging,
    enable_file_logging=settings.enable_file_logging,
)

logger = logging.getLogger(__name__)

# [FIX] Windows Asyncio/Playwright compatibility
if sys.platform.startswith("win"):
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# Third-party Imports
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from .api.v1 import (
    admin_router,
    articles_router,
    auth_router,
    events_router,
    health_router,
    stats_router,
    users_router,
)
from .core import auth, broadcast, database, sources, ws
from .models import User, RescueHotline
from .middleware.limiter import limiter
from .tasks.crawler import cleanup_old_pending_articles, process_once
from .tasks.source_monitor import monitor_now
from .utils.logging import rotate_logs

# --- SCHEDULER SETUP (Global) ---
job_defaults = {"coalesce": True, "max_instances": 2, "misfire_grace_time": 300}
scheduler = BackgroundScheduler(timezone=settings.app_timezone, job_defaults=job_defaults)

# app.state.limiter and handler set after app initialization


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 0. Database Initialization & Migration
    # Use sync engine for schema operations (backward compatibility)
    database.Base.metadata.create_all(bind=database.sync_engine)

    # [MIGRATION] Auto-patch schema for new columns
    try:

        def run_migrations():
            with database.sync_engine.connect() as conn:
                # 1. Articles Audit Fields
                columns = inspect(database.sync_engine).get_columns("articles")
                col_names = [c["name"] for c in columns]

                if "moderated_by" not in col_names:
                    logger.info("Migrating: Adding moderated_by to articles")
                    conn.execute(
                        text(
                            "ALTER TABLE articles ADD COLUMN IF NOT EXISTS moderated_by INTEGER REFERENCES users(id)"
                        )
                    )

                if "moderated_at" not in col_names:
                    logger.info("Migrating: Adding moderated_at to articles")
                    conn.execute(
                        text("ALTER TABLE articles ADD COLUMN IF NOT EXISTS moderated_at TIMESTAMP")
                    )

                # 2. Users Token Version
                u_columns = inspect(database.sync_engine).get_columns("users")
                u_col_names = [c["name"] for c in u_columns]

                if "token_version" not in u_col_names:
                    logger.info("Migrating: Adding token_version to users")
                    conn.execute(
                        text(
                            "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER DEFAULT 1"
                        )
                    )

                # 3. Spatial Indices for Bbox filtering
                try:
                    conn.execute(
                        text("CREATE INDEX IF NOT EXISTS ix_event_coords ON events (lat, lon)")
                    )
                    conn.execute(
                        text(
                            "CREATE INDEX IF NOT EXISTS ix_crowd_coords ON crowdsourced_reports (lat, lon)"
                        )
                    )
                except Exception as ex:
                    logger.warning(f"Could not create spatial indices: {ex}")

                conn.commit()

        await asyncio.to_thread(run_migrations)
    except Exception as e:
        logger.error(f"Migration failed: {e}")

    # 0.1 Seed Fixed Admin Accounts
    # Use sync session for seeding (backward compatibility)
    db = None
    try:
        db = next(database.get_db_sync())
        default_admin_pw = getattr(settings, "default_admin_password", "admin123")
        created_count = 0
        for email in settings.fixed_admin_emails:
            user = db.query(User).filter(User.email == email).first()
            if not user:
                hashed = auth.get_password_hash(default_admin_pw)
                new_admin = User(
                    email=email,
                    hashed_password=hashed,
                    full_name="Administrator",
                    role="admin",
                    favorite_province=None,
                )
                db.add(new_admin)
                created_count += 1
        if created_count > 0:
            db.commit()
            logger.info(f"[SEED] Created {created_count} Admin accounts.")
    except Exception as e:
        logger.error(f"[SEED] Failed to seed admins: {e}")
    finally:
        if db:
            db.close()

    # 0.1.1 Seed Rescue Hotlines
    db = None
    try:
        db = next(database.get_db_sync())
        hotline_count = db.query(RescueHotline).count()
        if hotline_count == 0:
            import json
            import os

            seed_path = os.path.join(os.path.dirname(__file__), "hotlines_seed.json")
            if os.path.exists(seed_path):
                with open(seed_path, "r", encoding="utf-8") as f:
                    hotlines_data = json.load(f)
                    for h_data in hotlines_data:
                        # Remove id and updated_at to let DB handle them
                        h_data.pop("id", None)
                        h_data.pop("updated_at", None)
                        db.add(RescueHotline(**h_data))
                db.commit()
                logger.info(f"[SEED] Seeded {len(hotlines_data)} Rescue Hotlines.")
    except Exception as e:
        logger.error(f"[SEED] Failed to seed hotlines: {e}")
    finally:
        if db:
            db.close()

    # 0.2 Capture Main Loop for Broadcast
    try:
        loop = asyncio.get_running_loop()
        broadcast.set_main_loop(loop)
        ws.manager.set_main_loop(loop)
    except RuntimeError:
        pass

    # 1. Scheduler Configuration
    # Optimized: Use Source.tier directly instead of string matching
    tier1_sources = [s.name for s in sources.SOURCES if s.tier == 1]
    tier2_sources = [s.name for s in sources.SOURCES if s.tier == 2]

    # Startup Crawl (15s delay)
    tz = pytz.timezone(settings.app_timezone)
    scheduler.add_job(
        process_once,
        "date",
        run_date=datetime.now(tz) + timedelta(seconds=15),
        id="startup_crawl",
        replace_existing=True,
    )

    # Recurring Jobs
    scheduler.add_job(
        process_once,
        trigger=IntervalTrigger(minutes=90, jitter=60),
        kwargs={"only_sources": tier1_sources},
        id="crawl_group1_critical",
        replace_existing=True,
    )
    scheduler.add_job(
        process_once,
        trigger=IntervalTrigger(minutes=180, jitter=120),
        kwargs={"only_sources": tier2_sources},
        id="crawl_group2_major",
        replace_existing=True,
    )
    scheduler.add_job(
        process_once,
        trigger=IntervalTrigger(minutes=360, jitter=300),
        id="crawl_group3_full",
        replace_existing=True,
    )
    scheduler.add_job(
        lambda: asyncio.run(monitor_now()),
        trigger=IntervalTrigger(minutes=720, jitter=60),
        id="source_health_monitor",
        replace_existing=True,
    )
    scheduler.add_job(
        rotate_logs,
        trigger=IntervalTrigger(hours=12, jitter=60),
        id="log_rotation",
        replace_existing=True,
    )
    scheduler.add_job(
        cleanup_old_pending_articles,
        trigger=IntervalTrigger(hours=24, jitter=120),
        id="db_cleanup_pending",
        replace_existing=True,
    )

    import os

    if os.getenv("RUN_SCHEDULER", "true").lower() == "true":
        logger.info("Starting Background Scheduler...")
        scheduler.start()
    else:
        logger.info("Background Scheduler is DISABLED for this worker.")

    yield

    # Shutdown
    if scheduler.running:
        scheduler.shutdown(wait=False)
    # Close shared resources
    from .utils.html_scraper import HTMLScraper

    await HTMLScraper.close_client()
    logger.info("Application shutdown complete.")


app = FastAPI(
    title="Viet Disaster Watch API",
    version="0.1.0",
    description="API tổng hợp tin thiên tai từ báo (RSS/GNews RSS), phân loại & nhóm sự kiện.",
    lifespan=lifespan,
)

# Apply Rate Limiter
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Middlewares
app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add logging middleware
from .middleware.logging_middleware import LoggingMiddleware

app.add_middleware(LoggingMiddleware)

# [FIX] Trust Nginx Proxy Headers for correct Rate Limiting IP detection
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")


@app.middleware("http")
async def cdn_optimization_middleware(request: Request, call_next):
    """Ensures optimal caching for CDNs like Cloudflare and safe defaults."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Vary"] = "Accept-Encoding, Authorization"
    if not response.headers.get("Cache-Control"):
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, private"
    return response


# Routes
@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/docs")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "viet-disaster-watch"}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    try:
        await ws.manager.connect(websocket)
        while True:
            await websocket.receive_text()
    except Exception:
        pass
    finally:
        ws.manager.disconnect(websocket)


# Import error handlers
from .middleware.error_handler import (
    custom_exception_handler,
    http_exception_handler,
    validation_exception_handler,
    rate_limit_exception_handler,
    generic_exception_handler,
)
from .core.exceptions import BaseAPIException
from fastapi.exceptions import RequestValidationError
from slowapi.errors import RateLimitExceeded
from fastapi import HTTPException

# Register exception handlers
app.add_exception_handler(BaseAPIException, custom_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(RateLimitExceeded, rate_limit_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)

# Include API routers
app.include_router(health_router)
app.include_router(articles_router)
app.include_router(events_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(stats_router)
app.include_router(admin_router)


if __name__ == "__main__":
    import uvicorn

    # When running as worker, we use a single worker and no reloading
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
