"""HTTP client, schemas, error normalization, and fixture mock transport."""

from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError, ApiErrorDetail
from shared.client.mock import FixtureMockTransport
from shared.client.schemas import (
    AvailabilityResponse,
    AvailabilitySlot,
    BookingResponse,
    CourseListResponse,
    CourseSummary,
    CreateBookingRequest,
    HealthResponse,
)

__all__ = [
    "ApiClientError",
    "ApiErrorDetail",
    "AvailabilityResponse",
    "AvailabilitySlot",
    "BookingResponse",
    "CourseListResponse",
    "CourseSummary",
    "CreateBookingRequest",
    "FixtureMockTransport",
    "HealthResponse",
    "ThirdGearClient",
]
