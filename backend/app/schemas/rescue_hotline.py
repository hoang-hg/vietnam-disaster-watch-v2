"""Rescue hotline schemas for API requests and responses."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RescueHotlineBase(BaseModel):
    """Base schema for rescue hotline."""

    province: str
    agency: str
    phone: str
    address: str | None = None


class RescueHotlineCreate(RescueHotlineBase):
    """Schema for creating a rescue hotline."""

    pass


class RescueHotlineUpdate(BaseModel):
    """Schema for updating a rescue hotline."""

    province: str | None = None
    agency: str | None = None
    phone: str | None = None
    address: str | None = None


class RescueHotlineOut(RescueHotlineBase):
    """Rescue hotline output schema."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    updated_at: datetime
