"""Reading and locking a learner's licence case."""

from datetime import date

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Booking, Entry
from app.modules.scheduling.rules import IST


def current_case(db: Session, learner_id: str) -> Entry | None:
    """The learner's licence entry, locked until the transaction ends.

    No database constraint keeps it to one per learner, so every writer must call
    this first: the advisory lock stops two of them both finding nothing.
    """
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:s,0))"),
        {"s": "licence:" + learner_id},
    )
    return db.scalar(
        select(Entry)
        .where(Entry.kind == "licence", Entry.learner_id == learner_id)
        .order_by(Entry.created_at.desc(), Entry.id.desc())
        .limit(1)
        .with_for_update()
    )


def booked_test_outside(db: Session, case: Entry, data: dict) -> date | None:
    """Day of a booked test that the new licence dates would no longer cover."""
    attempts = db.scalars(
        select(Entry).where(Entry.kind == "attempt", Entry.learner_id == case.learner_id)
    )
    for attempt in attempts:
        if attempt.data.get("licence_id") != case.id or attempt.data.get("result") != "pending":
            continue
        booking = db.get(Booking, attempt.data["booking_id"])
        if booking is None or booking.status == "cancelled":
            continue
        day = booking.starts_at.astimezone(IST).date()
        if not data["eligible_on"] <= str(day) <= data["expires_on"]:
            return day
    return None
