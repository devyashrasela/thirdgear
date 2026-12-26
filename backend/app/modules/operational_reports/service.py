"""Operational analytics and instructor pay services (B07)."""

from collections import Counter
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Booking, Entry, Instructor
from app.modules.fleet.papers import entry_day
from app.modules.scheduling.rules import IST
from app.security import require


def _validate_window(start: date, end: date) -> tuple[datetime, datetime]:
    require(start < end, 422, "INVALID_DATE", "End date must be after start date.")
    return (
        datetime.combine(start, time.min, tzinfo=IST),
        datetime.combine(end, time.min, tzinfo=IST),
    )


def instructor_pay_report(
    db: Session,
    *,
    start: date,
    end: date,
    hourly_rate_paise: int,
) -> dict[str, object]:
    """Instructor earnings = taught minutes * hourly_rate_paise / 60 rounded, both dates included."""
    require(hourly_rate_paise > 0, 422, "INVALID_RATE", "Hourly rate must be positive.")
    require(start <= end, 422, "INVALID_DATE", "Choose a valid reporting period.")
    window_start, window_end = _validate_window(start, end + timedelta(days=1))

    instructors = {row.id: row.name for row in db.scalars(select(Instructor))}
    minutes_by_instructor: dict[str, int] = {}
    lessons_by_instructor: dict[str, int] = {}

    for booking in db.scalars(select(Booking).where(Booking.status == "complete")):
        if not (window_start <= booking.starts_at < window_end):
            continue
        taught_minutes = int((booking.ends_at - booking.starts_at).total_seconds() // 60)
        minutes_by_instructor[booking.instructor_id] = (
            minutes_by_instructor.get(booking.instructor_id, 0) + taught_minutes
        )
        lessons_by_instructor[booking.instructor_id] = (
            lessons_by_instructor.get(booking.instructor_id, 0) + 1
        )

    items = []
    for inst_id, taught_minutes in minutes_by_instructor.items():
        earnings_paise = round(taught_minutes * hourly_rate_paise / 60)
        items.append(
            {
                "instructor_id": inst_id,
                "instructor_name": instructors.get(inst_id, "Unknown"),
                "lessons_completed": lessons_by_instructor[inst_id],
                "taught_minutes": taught_minutes,
                "earnings_paise": earnings_paise,
            }
        )
    items.sort(key=lambda row: row["instructor_name"])

    return {
        "start": str(start),
        "end": str(end),
        "hourly_rate_paise": hourly_rate_paise,
        "items": items,
        "total_earnings_paise": sum(row["earnings_paise"] for row in items),
    }


def operational_metrics(
    db: Session,
    *,
    start: date,
    end: date,
) -> dict[str, object]:
    """Operational metrics for dashboard/reports using IST window [start, end)."""
    window_start, window_end = _validate_window(start, end)

    completed_lessons = 0
    taught_minutes = 0
    for booking in db.scalars(select(Booking).where(Booking.status == "complete")):
        if window_start <= booking.starts_at < window_end:
            completed_lessons += 1
            taught_minutes += int((booking.ends_at - booking.starts_at).total_seconds() // 60)

    stranded_bookings = len(
        list(db.scalars(select(Booking).where(Booking.status == "needs_reassignment")))
    )
    incidents = [
        entry
        for entry in db.scalars(select(Entry).where(Entry.kind == "incident"))
        if start <= entry_day(entry) < end
    ]
    active_incidents = sum(1 for entry in incidents if entry.data.get("status") == "open")
    by_vehicle = Counter(entry.vehicle_id for entry in incidents)

    first_attempts_by_learner: dict[str, Entry] = {}
    attempts = sorted(
        db.scalars(select(Entry).where(Entry.kind == "attempt")),
        key=lambda e: e.created_at,
    )
    for attempt in attempts:
        if attempt.learner_id and attempt.learner_id not in first_attempts_by_learner:
            first_attempts_by_learner[attempt.learner_id] = attempt

    results = [
        entry.data.get("result")
        for entry in first_attempts_by_learner.values()
        if window_start <= entry.created_at < window_end
        and entry.data.get("result") in ("passed", "failed")
    ]
    first_attempts = len(results)
    first_passes = results.count("passed")

    return {
        "start": str(start),
        "end": str(end),
        "completed_lessons": completed_lessons,
        "taught_minutes": taught_minutes,
        "active_incidents": active_incidents,
        "breakdowns_by_vehicle": dict(by_vehicle.most_common()),
        "stranded_bookings": stranded_bookings,
        "first_attempts": first_attempts,
        "first_passes": first_passes,
        "first_pass_rate": (
            round(first_passes / first_attempts, 4) if first_attempts > 0 else None
        ),
    }
