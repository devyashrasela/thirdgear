"""Idempotent lesson reminder job.

Usage:
    uv run python -m app.jobs.reminders
"""

from datetime import datetime, timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Booking, Notice, now
from app.modules.scheduling.rules import IST


def enqueue_lesson_reminders(
    db: Session,
    *,
    horizon_hours: int = 24,
    clock_now: datetime | None = None,
) -> int:
    """Queue reminder notices for upcoming scheduled lessons inside horizon_hours.

    Uses a unique dedupe key per booking version so repeated runs create no duplicates.
    Returns the number of newly queued notices.
    """
    current = clock_now if clock_now is not None else now()
    cutoff = current + timedelta(hours=horizon_hours)

    existing_keys = {
        row.dedupe for row in db.scalars(select(Notice))
    }
    upcoming = [
        booking
        for booking in db.scalars(select(Booking).where(Booking.status == "scheduled"))
        if current < booking.starts_at <= cutoff
    ]

    created = 0
    for booking in upcoming:
        dedupe = f"reminder:{booking.id}:{booking.version}"
        if dedupe in existing_keys:
            continue
        start_ist = booking.starts_at.astimezone(IST).strftime("%d %b at %H:%M IST")
        db.add(
            Notice(
                learner_id=booking.learner_id,
                dedupe=dedupe,
                message=f"Reminder: your driving lesson is scheduled for {start_ist}.",
                status="pending",
            )
        )
        existing_keys.add(dedupe)
        created += 1

    db.flush()
    return created


def main() -> None:
    settings = Settings()
    if settings.database_url is None:
        raise RuntimeError("Set DATABASE_URL before running the reminder job.")
    engine = create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,
    )
    try:
        with Session(engine) as session:
            count = enqueue_lesson_reminders(session)
            session.commit()
            print(f"Queued {count} reminder notification(s).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
