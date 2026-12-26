"""Reading and locking a learner's licence case."""

from datetime import date

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Booking, Entry, Vehicle
from app.modules.scheduling.rules import IST


def lock_licence(db: Session, learner_id: str) -> None:
    """Serialise writers of one learner's licence.

    Take it after any existing booking lock and before the licence row and resource locks.
    """
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:s,0))"),
        {"s": "licence:" + learner_id},
    )


def attempts_on(db: Session, case: Entry, rows: list[Entry] | None = None) -> list[Entry]:
    """Test attempts made on the licence now on file, oldest first."""
    renewal = len(case.data.get("history", []))
    if rows is None:
        rows = db.scalars(
            select(Entry).where(Entry.kind == "attempt", Entry.learner_id == case.learner_id)
        )
    return sorted(
        (
            row
            for row in rows
            if row.learner_id == case.learner_id
            and row.data.get("licence_id") == case.id and row.data.get("renewal", 0) == renewal
        ),
        key=lambda row: (row.created_at, row.id),
    )


def passed_classes(
    db: Session, case: Entry, attempts: list[Entry] | None = None
) -> set[str]:
    """Vehicle classes already passed on the licence now on file."""
    classes = set()
    for attempt in attempts_on(db, case) if attempts is None else attempts:
        if attempt.data.get("result") != "passed":
            continue
        booking = db.get(Booking, attempt.data["booking_id"])
        if booking is not None:
            classes.add(db.get(Vehicle, booking.vehicle_id).vehicle_class)
    return classes


def stage_from_attempts(db: Session, case: Entry) -> str:
    """Where the learner stands once a pending test is withdrawn."""
    results = [row.data.get("result") for row in attempts_on(db, case)]
    if "pending" in results:
        return "booked"
    graded = [result for result in results if result in ("passed", "failed")]
    return graded[-1] if graded else "learner_licence"


def current_case(db: Session, learner_id: str) -> Entry | None:
    """The learner's licence entry, locked until the transaction ends.

    No database constraint keeps it to one per learner, so every writer must call
    this first: the advisory lock stops two of them both finding nothing.
    """
    lock_licence(db, learner_id)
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
