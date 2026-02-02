"""Event schemas for API requests and responses."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from .article import ArticleOut


class EventOut(BaseModel):
    """Event output schema for API responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    title: str
    disaster_type: str
    province: str
    commune: str | None = None
    village: str | None = None
    route: str | None = None
    location_description: str | None = None
    cause: str | None = None
    characteristics: str | None = None
    started_at: datetime
    last_updated_at: datetime
    deaths: int | None = 0
    missing: int | None = 0
    injured: int | None = 0
    damage_billion_vnd: float | None = 0.0
    lat: float | None = None
    lon: float | None = None
    details: dict | None = None

    confidence: float
    sources_count: int
    articles_count: int = 0
    needs_verification: bool = False
    image_url: str | None = None
    source: str | None = None
    source_url: str | None = None


class EventDetailOut(EventOut):
    """Event detail output schema with associated articles."""

    articles: list[ArticleOut]


class EventUpdate(BaseModel):
    """Event update schema for PUT requests."""

    title: str | None = None
    disaster_type: str | None = None
    province: str | None = None
    commune: str | None = None
    village: str | None = None
    route: str | None = None
    location_description: str | None = None
    cause: str | None = None
    characteristics: str | None = None
    deaths: int | None = None
    missing: int | None = None
    injured: int | None = None
    damage_billion_vnd: float | None = None
    needs_verification: bool | None = None
    started_at: datetime | None = None
