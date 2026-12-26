"""Pydantic v2 schemas matching the ThirdGear HTTP contract examples."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Response for GET /health."""

    status: str


class CourseSummary(BaseModel):
    """Course item returned by GET /courses."""

    id: UUID
    name: str
    fee_paise: int = Field(ge=0)
    pricing_unit: Literal["course", "lesson"]
    lesson_minutes: int = Field(gt=0)
    included_road_lessons: int | None = Field(default=None, ge=0)


class CourseListResponse(BaseModel):
    """Paginated response for GET /courses."""

    items: list[CourseSummary]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)


class AvailabilitySlot(BaseModel):
    """Available lesson slot returned by GET /availability."""

    slot_id: str = Field(min_length=1)
    starts_at: datetime
    ends_at: datetime
    instructor_name: str
    vehicle_label: str


class AvailabilityResponse(BaseModel):
    """Response for GET /availability."""

    slots: list[AvailabilitySlot]


class CreateBookingRequest(BaseModel):
    """Request body for POST /bookings."""

    enrollment_id: UUID
    slot_id: str = Field(min_length=1)
    pickup_requested: bool = False


class BookingResponse(BaseModel):
    """Response for POST /bookings (201)."""

    id: UUID
    status: str
    version: int = Field(ge=1)
    starts_at: datetime
    ends_at: datetime
    remaining_unreserved: int = Field(ge=0)
