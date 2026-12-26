"""Free cancellation for lessons the school booked without being asked.

A learner did not choose these, so for 24 hours they may cancel or move one
without losing it, as long as it has not started.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Booking, Entry, now
from app.modules.scheduling.rules import (
    ACTIVE_BOOKING_STATUSES,
    cancellation_credit_cost,
)

KIND = "auto_booking"
GRACE = timedelta(hours=24)


def _marker(db: Session, booking: Booking) -> Entry | None:
    rows = db.scalars(
        select(Entry).where(Entry.kind == KIND, Entry.learner_id == booking.learner_id)
    )
    return next((e for e in rows if e.data["booking_id"] == booking.id), None)


def mark(db: Session, booking: Booking, *, author: str, at: datetime) -> None:
    until = (at + GRACE).isoformat()
    entry = _marker(db, booking)
    if entry:
        entry.data = {**entry.data, "until": until}
        return
    db.add(
        Entry(
            kind=KIND,
            learner_id=booking.learner_id,
            author=author,
            data={"booking_id": booking.id, "until": until},
        )
    )


def end(db: Session, booking: Booking) -> None:
    """A learner who moves the lesson has now chosen it."""
    entry = _marker(db, booking)
    if entry:
        entry.data = {**entry.data, "until": now().isoformat()}


def credit_cost(db: Session, booking: Booking, *, at: datetime) -> int:
    cost = cancellation_credit_cost(
        booking.starts_at, at=at, kind=booking.kind, status=booking.status
    )
    # Only a charge can be waived, so most bookings never look for a marker.
    if not cost or booking.status not in ACTIVE_BOOKING_STATUSES or booking.starts_at <= at:
        return cost
    entry = _marker(db, booking)
    return 0 if entry and datetime.fromisoformat(entry.data["until"]) > at else cost
