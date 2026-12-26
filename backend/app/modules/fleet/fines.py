"""Which lesson a car was on at a given moment, and what a fine record shows."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Booking, Entry, Instructor, Learner, public

SWAP_KIND = "vehicle_swap"
DRIVEN = ("scheduled", "in_progress", "complete")


def swaps_by_booking(db: Session) -> dict[str, list[tuple[datetime, str]]]:
    """For each booking moved between cars: when, and which car it left."""
    moves: dict[str, list[tuple[datetime, str]]] = {}
    for entry in db.scalars(select(Entry).where(Entry.kind == SWAP_KIND)):
        moves.setdefault(entry.data["booking_id"], []).append(
            (datetime.fromisoformat(entry.data["at"]), entry.vehicle_id)
        )
    return {booking_id: sorted(rows) for booking_id, rows in moves.items()}


def drove(booking: Booking, vehicle_id: str, when: datetime, swaps) -> bool:
    """Whether this lesson was in this car at that moment, allowing for later swaps."""
    if not booking.starts_at <= when < booking.ends_at:
        return False
    later = [car for at, car in swaps.get(booking.id, []) if at > when]
    if later:
        # It may since have been flagged for want of a car, but it was in this one then.
        return later[0] == vehicle_id and booking.status in (*DRIVEN, "needs_reassignment")
    return booking.vehicle_id == vehicle_id and booking.status in DRIVEN


def lesson_in_car(db: Session, vehicle_id: str, when: datetime) -> Booking | None:
    swaps = swaps_by_booking(db)
    covering = db.scalars(select(Booking).where(Booking.starts_at <= when, Booking.ends_at > when))
    return next((b for b in covering if drove(b, vehicle_id, when, swaps)), None)


def fine_status(entry: Entry) -> str:
    # Records from before the status was stored.
    return entry.data.get("status") or (
        "confirmed" if entry.data.get("attribution_reviewed_by") else "unassigned"
    )


def fine_view(db: Session, entry: Entry) -> dict[str, object]:
    """A fine with the lesson it points to and the name of whoever was confirmed."""
    data = entry.data
    booking_id = data.get("confirmed_booking_id") or data.get("possible_booking_id")
    booking = db.get(Booking, booking_id) if booking_id else None
    lesson = None
    if booking:
        learner = db.get(Learner, booking.learner_id)
        teacher = db.get(Instructor, booking.instructor_id)
        lesson = {
            "id": booking.id,
            "starts_at": booking.starts_at,
            "learner_id": booking.learner_id,
            "learner_name": learner.name if learner else "Learner",
            "instructor_id": booking.instructor_id,
            "instructor_name": teacher.name if teacher else "Instructor",
        }
    driver = None
    if entry.learner_id:
        driver = db.get(Learner, entry.learner_id)
    elif entry.instructor_id:
        driver = db.get(Instructor, entry.instructor_id)
    return {
        **public(entry),
        "data": {**data, "status": fine_status(entry)},
        "booking": lesson,
        "driver_name": driver.name if driver else None,
    }
