"""Schemas package - Pydantic models for API requests and responses."""

# Article schemas
from .article import ArticleOut

# Event schemas
from .event import EventDetailOut, EventOut, EventUpdate

# User schemas
from .user import CrowdsourcedReportCreate, CrowdsourcedReportOut, NotificationOut

# Rescue hotline schemas
from .rescue_hotline import (
    RescueHotlineCreate,
    RescueHotlineOut,
    RescueHotlineUpdate,
)

# Re-export all schemas for backward compatibility
__all__ = [
    # Article
    "ArticleOut",
    # Event
    "EventOut",
    "EventDetailOut",
    "EventUpdate",
    # User
    "CrowdsourcedReportOut",
    "CrowdsourcedReportCreate",
    "NotificationOut",
    # Rescue Hotline
    "RescueHotlineBase",
    "RescueHotlineCreate",
    "RescueHotlineUpdate",
    "RescueHotlineOut",
]
