"""API v1 routers."""

from .admin import router as admin_router
from .articles import router as articles_router
from .auth import router as auth_router
from .events import router as events_router
from .health import router as health_router
from .stats import router as stats_router
from .users import router as users_router

__all__ = [
    "admin_router",
    "articles_router",
    "auth_router",
    "events_router",
    "health_router",
    "stats_router",
    "users_router",
]
