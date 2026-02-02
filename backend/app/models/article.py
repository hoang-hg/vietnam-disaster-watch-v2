"""Article model."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    domain: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(Text, index=True)
    url: Mapped[str] = mapped_column(Text)
    canonical_url: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    published_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), index=True
    )
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # extracted details matching the user's report format
    disaster_type: Mapped[str] = mapped_column(String(32), index=True, default="unknown")
    province: Mapped[str] = mapped_column(String(64), index=True, default="unknown")
    commune: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    village: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    route: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)
    cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    characteristics: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    landmark: Mapped[str | None] = mapped_column(String(128), index=True, nullable=True)

    stage: Mapped[str] = mapped_column(String(32), index=True, default="INCIDENT")
    event_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    deaths: Mapped[int | None] = mapped_column(Integer, nullable=True)
    missing: Mapped[int | None] = mapped_column(Integer, nullable=True)
    injured: Mapped[int | None] = mapped_column(Integer, nullable=True)
    damage_billion_vnd: Mapped[float | None] = mapped_column(Float, nullable=True)

    agency: Mapped[str | None] = mapped_column(String(256), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    full_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_broken: Mapped[bool] = mapped_column(
        Boolean, default=False, index=True
    )  # 0=no, 1=yes/broken
    impact_details: Mapped[dict | None] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=True
    )

    event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id"), nullable=True, index=True)

    # Audit trail for moderation actions
    moderated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    moderated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    event = relationship("Event", back_populates="articles")

    needs_verification: Mapped[bool] = mapped_column(Boolean, default=False)  # 0=no, 1=yes

    # 3-Tier filtering status
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Unique identifier for content to prevent re-crawling rejected news
    news_hash: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)

    __table_args__ = (
        UniqueConstraint("domain", "url", name="uq_article_url"),
        Index("ix_article_status_published", status, published_at),
        Index("ix_article_status_province_date", status, province, published_at),
        Index("ix_article_status_type_date", status, disaster_type, published_at),
        Index("ix_article_prov_type_date", province, disaster_type, published_at),
        Index("ix_article_event_status", event_id, status),
        Index("ix_article_source_published", source, published_at),
        Index("ix_article_domain_published", domain, published_at),
    )
