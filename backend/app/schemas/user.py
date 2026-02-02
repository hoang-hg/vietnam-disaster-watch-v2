"""User-related schemas for API requests and responses."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class CrowdsourcedReportOut(BaseModel):
    """Crowdsourced report output schema."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None = None
    event_id: int | None = None
    province: str | None = None
    lat: float | None = None
    lon: float | None = None
    description: str
    image_url: str | None = None

    name: str | None = None
    phone: str | None = None
    address: str | None = None

    status: str
    created_at: datetime


class CrowdsourcedReportCreate(BaseModel):
    """Schema for creating a crowdsourced report."""

    event_id: int | None = None
    province: str | None = None
    lat: float | None = None
    lon: float | None = None
    description: str
    image_url: str | None = None

    name: str = "Khách"  # Default for guests
    phone: str | None = None
    address: str | None = None


class NotificationOut(BaseModel):
    """Notification output schema."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    title: str
    message: str
    link: str | None = None
    is_read: bool
    created_at: datetime
