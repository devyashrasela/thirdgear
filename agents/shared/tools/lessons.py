"""Lesson availability, booking, reschedule, and cancellation tools."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.schemas import (
    AvailabilityResponse,
    BookingListResponse,
    BookingResponse,
    CancelBookingRequest,
    CreateBookingRequest,
    RescheduleBookingRequest,
)
from shared.tools.learner import UnverifiedCallerError

IST = timezone(timedelta(hours=5, minutes=30))


def format_ist(value: datetime) -> str:
    """Render an aware instant as an absolute IST date and time."""
    return value.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


class BookingAttemptResult(BaseModel):
    """Structured outcome of booking, moving, or cancelling a lesson."""

    outcome: Literal["booked", "rescheduled", "cancelled", "conflict"]
    message: str
    booking: BookingResponse | None = None
    error_code: str | None = None
    needs_fresh_search: bool = False


def _require_verified(context: RequestContext) -> str:
    if not context.verified or context.bearer_token is None:
        raise UnverifiedCallerError("Identity verification is required for lesson actions.")
    return context.bearer_token


async def available_slots(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    enrollment_id: UUID,
    date: str,
    from_time: str,
    to_time: str,
) -> AvailabilityResponse:
    """Fetch available slots for a verified learner."""
    token = _require_verified(context)
    return await client.get_availability(
        enrollment_id=enrollment_id,
        date=date,
        from_time=from_time,
        to_time=to_time,
        bearer_token=token,
    )


async def my_lessons(
    client: ThirdGearClient, context: RequestContext
) -> BookingListResponse:
    """List bookings for a verified learner."""
    token = _require_verified(context)
    return await client.list_bookings(bearer_token=token)


async def lesson_details(
    client: ThirdGearClient, context: RequestContext, *, booking_id: UUID
) -> BookingResponse:
    """Fetch details and current cancellation credit cost for one booking."""
    token = _require_verified(context)
    return await client.get_booking(booking_id, bearer_token=token)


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

    credits = (
        f" Remaining unreserved credits: {booking.remaining_unreserved}."
        if booking.remaining_unreserved is not None
        else ""
    )
    return BookingAttemptResult(
        outcome="booked",
        message=(
            f"Lesson booked ({booking.status}, v{booking.version}) from "
            f"{format_ist(booking.starts_at)} to {format_ist(booking.ends_at)}.{credits}"
        ),
        booking=booking,
    )


async def move_lesson(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    booking_id: UUID,
    slot_id: str,
    expected_version: int,
) -> BookingAttemptResult:
    """Reschedule a booking atomically, recovering cleanly on stale slot/version conflicts."""
    token = _require_verified(context)
    payload = RescheduleBookingRequest(slot_id=slot_id, expected_version=expected_version)
    try:
        booking = await client.reschedule_booking(
            booking_id,
            payload,
            bearer_token=token,
            idempotency_key=context.intent_id,
        )
    except ApiClientError as exc:
        if exc.status_code == 409 and exc.code in ("SLOT_UNAVAILABLE", "STALE_VERSION"):
            return BookingAttemptResult(
                outcome="conflict",
                message=f"{exc.message} Your original lesson is unchanged; please pick a new slot.",
                error_code=exc.code,
                needs_fresh_search=True,
            )
        raise

    return BookingAttemptResult(
        outcome="rescheduled",
        message=(
            f"Lesson moved (v{booking.version}) to "
            f"{format_ist(booking.starts_at)} - {format_ist(booking.ends_at)}."
        ),
        booking=booking,
    )


async def cancel_lesson(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    booking_id: UUID,
    expected_version: int,
    accepted_credit_cost: int,
) -> BookingAttemptResult:
    """Cancel a booking with explicit version and accepted credit-cost confirmation."""
    token = _require_verified(context)
    payload = CancelBookingRequest(
        expected_version=expected_version,
        accepted_credit_cost=accepted_credit_cost,
    )
    try:
        booking = await client.cancel_booking(
            booking_id,
            payload,
            bearer_token=token,
            idempotency_key=context.intent_id,
        )
    except ApiClientError as exc:
        if exc.status_code == 409 and exc.code in ("CONFIRMATION_CHANGED", "STALE_VERSION"):
            return BookingAttemptResult(
                outcome="conflict",
                message=f"{exc.message} Please review the updated cancellation terms first.",
                error_code=exc.code,
                needs_fresh_search=True,
            )
        raise

    return BookingAttemptResult(
        outcome="cancelled",
        message=f"Lesson cancelled (v{booking.version}).",
        booking=booking,
    )
