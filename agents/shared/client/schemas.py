"""Pydantic v2 schemas matching the ThirdGear HTTP contract."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, Field


class HealthResponse(BaseModel):
    """Response for GET /health."""

    status: str


class SchoolInfo(BaseModel):
    """Public school summary returned by GET /school."""

    name: str
    timezone: str = "Asia/Kolkata"
    phone: str | None = None
    address: str | None = None


class CourseSummary(BaseModel):
    """Course item returned by GET /courses."""

    id: UUID
    name: str
    fee_paise: int = Field(ge=0)
    pricing_unit: Literal["course", "lesson"] | None = None
    lesson_minutes: int = Field(gt=0)
    included_road_lessons: int | None = Field(default=None, ge=0)
    lessons: int | None = Field(default=None, ge=0)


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


class RescheduleBookingRequest(BaseModel):
    """Request body for POST /bookings/{id}/reschedule."""

    slot_id: str = Field(min_length=1)
    expected_version: int = Field(ge=1)


class CancelBookingRequest(BaseModel):
    """Request body for POST /bookings/{id}/cancel."""

    expected_version: int = Field(ge=1)
    accepted_credit_cost: int = Field(ge=0)


class BookingResponse(BaseModel):
    """Response for booking create/reschedule/cancel."""

    id: UUID
    status: str
    version: int = Field(ge=1)
    starts_at: datetime
    ends_at: datetime
    remaining_unreserved: int | None = None
    cancellation_credit_cost: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("credit_cost", "cancellation_credit_cost"),
    )


class BookingListResponse(BaseModel):
    """Paginated response for GET /bookings."""

    items: list[BookingResponse]


class CreateEnquiryRequest(BaseModel):
    """Request body for POST /enquiries matching backend Lead schema."""

    name: str = Field(min_length=1)
    phone: str = Field(min_length=6)
    course_id: UUID
    pickup: str = ""
    notes: str = ""
    source: Literal["phone", "telegram"] = "phone"
    licence_holder: bool = False
    consent: Literal[True] = True


class EnquiryResponse(BaseModel):
    """Reference-only response for POST /enquiries (201)."""

    id: UUID
    stage: str = "new"


class AssistanceRequest(BaseModel):
    """Request body for POST /assistance."""

    contact: str = Field(min_length=4)
    reason: str = Field(min_length=2)
    consent: Literal[True] = True


class AssistanceResponse(BaseModel):
    """Reference-only response for POST /assistance (201)."""

    id: UUID
    status: str = "queued"


class UnlinkResponse(BaseModel):
    """Response for DELETE /me/channels/{ch}."""

    status: str = "unlinked"


class AgentSessionRequest(BaseModel):
    """Request body for POST /agent/link and POST /agent/session (backend Exchange)."""

    external: str = Field(min_length=1)
    code: str | None = None


class AgentSessionResponse(BaseModel):
    """Scoped token response for POST /agent/link and POST /agent/session."""

    access_token: str
    actor_id: UUID | None = None


class LearnerProfile(BaseModel):
    """Response for GET /me/profile."""

    id: UUID
    name: str
    phone: str


class CreditSummary(BaseModel):
    """Lesson credit counts for one enrollment."""

    total: int
    reserved: int
    consumed: int
    remaining_unreserved: int


class EnrollmentSummary(BaseModel):
    """Item in GET /me/enrollments."""

    id: UUID
    course: str
    credit_summary: CreditSummary


class EnrollmentListResponse(BaseModel):
    """Response for GET /me/enrollments."""

    items: list[EnrollmentSummary]


class BillingSummary(BaseModel):
    """Learner balance across all courses, returned by GET /me/billing."""

    charged_paise: int
    paid_paise: int
    due_paise: int


class LessonFeedback(BaseModel):
    """Instructor feedback stored on a completed lesson."""

    notes: str | None = None


class CompletedLesson(BaseModel):
    """Item in GET /me/progress."""

    starts_at: datetime
    feedback: LessonFeedback = Field(default_factory=LessonFeedback)


class ProgressResponse(BaseModel):
    """Response for GET /me/progress (completed lessons, newest first)."""

    items: list[CompletedLesson]


class ProgressSummary(BaseModel):
    """Progress figures shown to the learner, derived from two API calls."""

    completed_lessons: int = Field(ge=0)
    total_lessons: int = Field(ge=0)
    latest_note: str | None = None


class LicenceData(BaseModel):
    """Dates and stage held on one licence case."""

    stage: str
    issued_on: str | None = None
    eligible_on: str | None = None
    expires_on: str | None = None


class LicenceRecord(BaseModel):
    """Item in GET /me/licence."""

    data: LicenceData


class LicenceStatus(BaseModel):
    """Response for GET /me/licence (newest case first)."""

    items: list[LicenceRecord]


class ClaimedNotification(BaseModel):
    """Leased notification returned by POST /agent/notifications/claim."""

    id: UUID
    # The deployed claim route does not return the chat ID yet.
    external: str | None = None
    message: str
    dedupe: str | None = None


class ClaimNotificationsResponse(BaseModel):
    """Response for POST /agent/notifications/claim."""

    items: list[ClaimedNotification]


class AckNotificationResponse(BaseModel):
    """Response for POST /agent/notifications/{id}/ack."""

    status: str = "delivered"
