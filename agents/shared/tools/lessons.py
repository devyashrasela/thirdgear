"""Lesson availability and booking helpers."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.schemas import BookingResponse, CreateBookingRequest


class BookingAttemptResult(BaseModel):
    """Structured outcome of attempting to book a selected slot."""

    outcome: Literal["booked", "conflict"]
    message: str
    booking: BookingResponse | None = None
    error_code: str | None = None
    needs_fresh_search: bool = False


async def book_selected_slot(
    client: ThirdGearClient,
    *,
    enrollment_id: UUID,
    slot_id: str,
    pickup_requested: bool,
    bearer_token: str,
    idempotency_key: str,
) -> BookingAttemptResult:
    """Book a previously offered slot and prompt a fresh search on 409 SLOT_UNAVAILABLE."""
    request = CreateBookingRequest(
        enrollment_id=enrollment_id,
        slot_id=slot_id,
        pickup_requested=pickup_requested,
    )
    try:
        booking = await client.create_booking(
            request,
            bearer_token=bearer_token,
            idempotency_key=idempotency_key,
        )
    except ApiClientError as exc:
        if exc.is_slot_unavailable:
            return BookingAttemptResult(
                outcome="conflict",
                message=f"{exc.message} Please search availability again for another slot.",
                error_code=exc.code,
                needs_fresh_search=True,
            )
        raise

    return BookingAttemptResult(
        outcome="booked",
        message=(
            f"Lesson booked ({booking.status}, v{booking.version}) from "
            f"{booking.starts_at.isoformat()} to {booking.ends_at.isoformat()}. "
            f"Remaining unreserved credits: {booking.remaining_unreserved}."
        ),
        booking=booking,
    )
