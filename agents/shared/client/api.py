"""Async HTTPX client for allowlisted ThirdGear FastAPI endpoints."""

from typing import Self
from uuid import UUID

import httpx

from shared.client.errors import parse_api_error
from shared.client.mock import FixtureMockTransport
from shared.client.schemas import (
    AvailabilityResponse,
    BookingResponse,
    CourseListResponse,
    CourseSummary,
    CreateBookingRequest,
    HealthResponse,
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

        self._client = httpx.AsyncClient(
            base_url=self._settings.api_base_url.rstrip("/"),
            timeout=self._settings.request_timeout_seconds,
            transport=resolved_transport,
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
        response = await self._client.get("/health", headers=self._base_headers())
        if not response.is_success:
            raise parse_api_error(response)
        return HealthResponse.model_validate(response.json())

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
    ) -> AvailabilityResponse:
        """Call GET /availability."""
        response = await self._client.get(
            "/availability",
            params={
                "enrollment_id": str(enrollment_id),
                "date": date,
                "from": from_time,
                "to": to_time,
            },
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
