"""Repositories module - Data Access Layer."""

from .base import BaseRepository
from .article_repository import ArticleRepository
from .event_repository import EventRepository
from .user_repository import UserRepository
from .blacklist_repository import BlacklistRepository
from .crawler_status_repository import CrawlerStatusRepository
from .crowdsourced_report_repository import CrowdsourcedReportRepository
from .notification_repository import NotificationRepository
from .ai_feedback_repository import AiFeedbackRepository

__all__ = [
    "BaseRepository",
    "ArticleRepository",
    "EventRepository",
    "UserRepository",
    "BlacklistRepository",
    "CrawlerStatusRepository",
    "CrowdsourcedReportRepository",
    "NotificationRepository",
    "AiFeedbackRepository",
]
