"""Async HTTPX client for allowlisted ThirdGear FastAPI endpoints."""

import ssl
from typing import Self
from uuid import UUID

import httpx
import truststore

from shared.client.errors import parse_api_error
from shared.client.mock import FixtureMockTransport
from shared.client.schemas import (
    AckNotificationResponse,
    AgentSessionRequest,
    AgentSessionResponse,
    AssistanceRequest,
    AssistanceResponse,
    AvailabilityResponse,
    BillingSummary,
    BookingListResponse,
    BookingResponse,
    CancelBookingRequest,
    ClaimNotificationsResponse,
    CourseListResponse,
    CourseSummary,
    CreateBookingRequest,
    CreateEnquiryRequest,
    EnquiryResponse,
    EnrollmentListResponse,
    HealthResponse,
    InvoiceListResponse,
    LearnerProfile,
    LicenceStatus,
    ProgressResponse,
    RescheduleBookingRequest,
    SchoolInfo,
    UnlinkResponse,
)
from shared.settings import AgentSettings


class ThirdGearClient:
    """Allowlisted async API client supporting explicit http or mock mode."""

    def __init__(
        self,
        settings: AgentSettings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings or AgentSettings()
        if transport is not None:
            resolved_transport = transport
        elif self._settings.api_mode == "mock":
            resolved_transport = FixtureMockTransport(self._settings.contracts_dir)
        else:
            resolved_transport = None

        verify = (
            truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            if resolved_transport is None
            else True
        )
        self._client = httpx.AsyncClient(
            base_url=self._settings.api_base_url.rstrip("/"),
            timeout=self._settings.request_timeout_seconds,
            transport=resolved_transport,
            verify=verify,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTPX client."""
        await self._client.aclose()

    def _base_headers(
        self,
        *,
        bearer_token: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {}
        agent_key = self._settings.agent_service_key.get_secret_value()
        if agent_key:
            headers["X-Agent-Key"] = agent_key
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    async def get_health(self) -> HealthResponse:
        """Call GET /health."""
        # /health is served at the site root, outside the /api/v1 prefix.
        root = self._settings.api_base_url.rstrip("/").removesuffix("/api/v1")
        response = await self._client.get(f"{root}/health", headers=self._base_headers())
        if not response.is_success:
            raise parse_api_error(response)
        return HealthResponse.model_validate(response.json())

    async def get_school(self) -> SchoolInfo:
        """Call GET /school."""
        response = await self._client.get("/school", headers=self._base_headers())
        if not response.is_success:
            raise parse_api_error(response)
        return SchoolInfo.model_validate(response.json())

    async def list_courses(self, *, page: int = 1, page_size: int = 20) -> CourseListResponse:
        """Call GET /courses."""
        response = await self._client.get(
            "/courses",
            params={"page": page, "page_size": page_size},
            headers=self._base_headers(),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return CourseListResponse.model_validate(response.json())

    async def get_course(self, course_id: UUID) -> CourseSummary:
        """Call GET /courses/{course_id}."""
        response = await self._client.get(
            f"/courses/{course_id}",
            headers=self._base_headers(),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return CourseSummary.model_validate(response.json())

    async def get_availability(
        self,
        *,
        enrollment_id: UUID,
        date: str,
        from_time: str,
        to_time: str,
        bearer_token: str,
        preference: str | None = None,
    ) -> AvailabilityResponse:
        """Call GET /availability. preference filters on instructor gender."""
        response = await self._client.get(
            "/availability",
            params={
                "enrollment_id": str(enrollment_id),
                "date": date,
                "from": from_time,
                "to": to_time,
                **({"preference": preference} if preference else {}),
            },
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return AvailabilityResponse.model_validate(response.json())

    async def get_replacement_slots(
        self,
        booking_id: UUID,
        *,
        date: str,
        bearer_token: str,
        preference: str | None = None,
    ) -> AvailabilityResponse:
        """Call GET /bookings/{id}/slots, which ignores the lesson being moved."""
        response = await self._client.get(
            f"/bookings/{booking_id}/slots",
            params={"date": date, **({"preference": preference} if preference else {})},
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return AvailabilityResponse.model_validate(response.json())

    async def create_booking(
        self,
        payload: CreateBookingRequest,
        *,
        bearer_token: str,
        idempotency_key: str,
    ) -> BookingResponse:
        """Call POST /bookings with an explicit Idempotency-Key."""
        response = await self._client.post(
            "/bookings",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(
                bearer_token=bearer_token,
                idempotency_key=idempotency_key,
            ),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return BookingResponse.model_validate(response.json())

    async def create_enquiry(
        self,
        payload: CreateEnquiryRequest,
        *,
        idempotency_key: str,
    ) -> EnquiryResponse:
        """Call POST /enquiries."""
        response = await self._client.post(
            "/enquiries",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(idempotency_key=idempotency_key),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return EnquiryResponse.model_validate(response.json())

    async def request_assistance(
        self,
        payload: AssistanceRequest,
        *,
        idempotency_key: str,
    ) -> AssistanceResponse:
        """Call POST /assistance."""
        response = await self._client.post(
            "/assistance",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(idempotency_key=idempotency_key),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return AssistanceResponse.model_validate(response.json())

    async def link_telegram(self, payload: AgentSessionRequest) -> AgentSessionResponse:
        """Call POST /agent/link using the channel service credential."""
        response = await self._client.post(
            "/agent/link",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return AgentSessionResponse.model_validate(response.json())

    async def unlink_channel(
        self, channel: str, *, bearer_token: str
    ) -> UnlinkResponse:
        """Call DELETE /me/channels/{channel} using the learner's bearer token."""
        response = await self._client.delete(
            f"/me/channels/{channel}",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return UnlinkResponse.model_validate(response.json())

    async def exchange_agent_session(
        self, payload: AgentSessionRequest
    ) -> AgentSessionResponse:
        """Call POST /agent/session to obtain a scoped bearer token."""
        response = await self._client.post(
            "/agent/session",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return AgentSessionResponse.model_validate(response.json())

    async def get_balance(self, *, bearer_token: str) -> BillingSummary:
        """Call GET /me/billing for a verified learner."""
        response = await self._client.get(
            "/me/billing",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return BillingSummary.model_validate(response.json())

    async def list_bookings(self, *, bearer_token: str) -> BookingListResponse:
        """Call GET /bookings for the verified learner."""
        response = await self._client.get(
            "/bookings",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return BookingListResponse.model_validate(response.json())

    async def get_booking(self, booking_id: UUID, *, bearer_token: str) -> BookingResponse:
        """Call GET /bookings/{id}."""
        response = await self._client.get(
            f"/bookings/{booking_id}",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return BookingResponse.model_validate(response.json())

    async def reschedule_booking(
        self,
        booking_id: UUID,
        payload: RescheduleBookingRequest,
        *,
        bearer_token: str,
        idempotency_key: str,
    ) -> BookingResponse:
        """Call POST /bookings/{id}/reschedule."""
        response = await self._client.post(
            f"/bookings/{booking_id}/reschedule",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(
                bearer_token=bearer_token,
                idempotency_key=idempotency_key,
            ),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return BookingResponse.model_validate(response.json())

    async def cancel_booking(
        self,
        booking_id: UUID,
        payload: CancelBookingRequest,
        *,
        bearer_token: str,
        idempotency_key: str,
    ) -> BookingResponse:
        """Call POST /bookings/{id}/cancel."""
        response = await self._client.post(
            f"/bookings/{booking_id}/cancel",
            json=payload.model_dump(mode="json"),
            headers=self._base_headers(
                bearer_token=bearer_token,
                idempotency_key=idempotency_key,
            ),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return BookingResponse.model_validate(response.json())

    async def get_profile(self, *, bearer_token: str) -> LearnerProfile:
        """Call GET /me/profile."""
        response = await self._client.get(
            "/me/profile",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return LearnerProfile.model_validate(response.json())

    async def get_enrollments(self, *, bearer_token: str) -> EnrollmentListResponse:
        """Call GET /me/enrollments."""
        response = await self._client.get(
            "/me/enrollments",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return EnrollmentListResponse.model_validate(response.json())

    async def list_invoices(self, *, bearer_token: str) -> InvoiceListResponse:
        """Call GET /me/invoices."""
        response = await self._client.get(
            "/me/invoices",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return InvoiceListResponse.model_validate(response.json())

    async def get_progress(self, *, bearer_token: str) -> ProgressResponse:
        """Call GET /me/progress."""
        response = await self._client.get(
            "/me/progress",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return ProgressResponse.model_validate(response.json())

    async def get_licence(self, *, bearer_token: str) -> LicenceStatus:
        """Call GET /me/licence."""
        response = await self._client.get(
            "/me/licence",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return LicenceStatus.model_validate(response.json())

    async def get_documents(self, *, bearer_token: str) -> dict[str, str]:
        """Call GET /me/documents."""
        response = await self._client.get(
            "/me/documents",
            headers=self._base_headers(bearer_token=bearer_token),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return dict(response.json())

    async def claim_notifications(self) -> ClaimNotificationsResponse:
        """Call POST /agent/notifications/claim using the worker service key."""
        response = await self._client.post(
            "/agent/notifications/claim",
            json={},
            headers=self._base_headers(),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return ClaimNotificationsResponse.model_validate(response.json())

    async def ack_notification(
        self, notification_id: UUID, *, delivered: bool = True
    ) -> AckNotificationResponse:
        """Call POST /agent/notifications/{id}/ack."""
        response = await self._client.post(
            f"/agent/notifications/{notification_id}/ack",
            json={"delivered": delivered},
            headers=self._base_headers(),
        )
        if not response.is_success:
            raise parse_api_error(response)
        return AckNotificationResponse.model_validate(response.json())
