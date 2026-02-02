"""Event model."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(256), unique=True, index=True)  # clustering key
    title: Mapped[str] = mapped_column(Text, index=True)
    disaster_type: Mapped[str] = mapped_column(String(32), index=True)
    province: Mapped[str] = mapped_column(String(64), index=True)
    commune: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    village: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    route: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    characteristics: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    landmark: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    stage: Mapped[str] = mapped_column(String(32), index=True, default="INCIDENT")
    started_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    last_updated_at: Mapped[datetime] = mapped_column(DateTime, index=True)

    deaths: Mapped[int | None] = mapped_column(Integer, nullable=True)
    missing: Mapped[int | None] = mapped_column(Integer, nullable=True)
    injured: Mapped[int | None] = mapped_column(Integer, nullable=True)
    damage_billion_vnd: Mapped[float | None] = mapped_column(Float, nullable=True)

    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    confidence: Mapped[float] = mapped_column(
        Float, default=0.0
    )  # 0..1 based on multi-source agreement
    sources_count: Mapped[int] = mapped_column(Integer, default=1)
    needs_verification: Mapped[bool] = mapped_column(Boolean, default=False)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    articles = relationship("Article", back_populates="event")

    __table_args__ = (
        Index("ix_event_type_date", disaster_type, started_at),
        Index("ix_event_province_date", province, started_at),
        Index("ix_event_prov_type_date", province, disaster_type, started_at),
        # Speed up public visibility filters
        Index("ix_event_public_filter", confidence, needs_verification, sources_count),
        # Optimized for matching during crawl
        Index("ix_event_match_lookup", province, disaster_type, last_updated_at),
        Index("ix_event_last_updated", last_updated_at),
        # Spatial indices for Bbox filtering
        Index("ix_event_coords", lat, lon),
    )
