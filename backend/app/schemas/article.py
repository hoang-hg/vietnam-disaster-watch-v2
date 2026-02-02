"""Article schemas for API requests and responses."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ArticleOut(BaseModel):
    """Article output schema for API responses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    domain: str
    title: str
    url: str
    published_at: datetime
    disaster_type: str
    province: str
    commune: str | None = None
    village: str | None = None
    route: str | None = None
    cause: str | None = None
    characteristics: str | None = None
    location_description: str | None = None
    deaths: int | None = 0
    missing: int | None = 0
    injured: int | None = 0
    damage_billion_vnd: float | None = 0.0
    agency: str | None = None
    summary: str | None = None
    # full_text removed to prevent heavy payloads and N+1 queries in defer() scenarios
    is_broken: bool = False
    image_url: str | None = None
    event_id: int | None = None
    impact_details: dict | None = None
    needs_verification: bool = False
    status: str | None = None
    score: float | None = None
