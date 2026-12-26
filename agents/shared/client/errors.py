"""Normalized API error types and response parser."""

from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError


class ApiErrorDetail(BaseModel):
    """Standard backend error payload inside the {"error": ...} envelope."""

    code: str
    message: str
    fields: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None


class ApiErrorEnvelope(BaseModel):
    """Top-level backend error response shape."""

    error: ApiErrorDetail


class ApiClientError(Exception):
    """Normalized exception raised for non-2xx API responses."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        fields: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.fields = fields or {}
        self.request_id = request_id
        super().__init__(f"[{status_code} {code}] {message}")

    @property
    def is_slot_unavailable(self) -> bool:
        """Return True when the requested slot was taken or is no longer available."""
        return self.status_code == 409 and self.code == "SLOT_UNAVAILABLE"

    @property
    def is_conflict(self) -> bool:
        """Return True for any 409 conflict response."""
        return self.status_code == 409


def parse_api_error(response: httpx.Response) -> ApiClientError:
    """Parse an HTTP error response into a normalized ApiClientError."""
    try:
        envelope = ApiErrorEnvelope.model_validate(response.json())
        detail = envelope.error
        return ApiClientError(
            status_code=response.status_code,
            code=detail.code,
            message=detail.message,
            fields=detail.fields,
            request_id=detail.request_id,
        )
    except (ValueError, ValidationError):
        fallback_code = "SERVICE_UNAVAILABLE" if response.status_code >= 500 else "HTTP_ERROR"
        return ApiClientError(
            status_code=response.status_code,
            code=fallback_code,
            message=f"Request failed with status {response.status_code}.",
        )
