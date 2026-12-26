"""Pydantic v2 schemas matching the ThirdGear HTTP contract."""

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


class CreateEnquiryRequest(BaseModel):
    """Request body for POST /enquiries."""

    name: str = Field(min_length=1)
    phone: str = Field(min_length=6)
    course_id: UUID | None = None
    preferred_time: str | None = None
    pickup_area: str | None = None
    trial_requested: bool = False
    consent_given: bool
    source: Literal["voice", "telegram", "whatsapp"] = "voice"


class EnquiryResponse(BaseModel):
    """Reference-only response for POST /enquiries (201)."""

    id: UUID
    reference: str
    status: str = "new"


class AssistanceRequest(BaseModel):
    """Request body for POST /assistance."""

    contact: str = Field(min_length=4)
    reason: str = Field(min_length=2)
    consent_given: bool


class AssistanceResponse(BaseModel):
    """Reference-only response for POST /assistance (201)."""

    id: UUID
    reference: str
    status: str = "open"


class AgentLinkRequest(BaseModel):
    """Request body for POST /agent/link."""

    channel: Literal["telegram"] = "telegram"
    external_user_id: str = Field(min_length=1)
    code: str = Field(min_length=4)


class AgentLinkResponse(BaseModel):
    """Response for POST /agent/link and DELETE /agent/link."""

    linked: bool
    channel: str


class AgentUnlinkRequest(BaseModel):
    """Request body for DELETE /agent/link."""

    channel: Literal["telegram"] = "telegram"
    external_user_id: str = Field(min_length=1)


class AgentSessionRequest(BaseModel):
    """Request body for POST /agent/session."""

    channel: Literal["voice", "telegram"]
    external_user_id: str | None = None
    phone: str | None = None
    code: str | None = None


class AgentSessionResponse(BaseModel):
    """Scoped token response for POST /agent/session."""

    access_token: str
    actor_id: UUID
    expires_in_seconds: int = Field(gt=0)


class BillingSummary(BaseModel):
    """Learner balance summary returned by GET /me/billing."""

    enrollment_id: UUID
    total_paise: int = Field(ge=0)
    paid_paise: int = Field(ge=0)
    due_paise: int = Field(ge=0)
