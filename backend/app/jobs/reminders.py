"""Idempotent lesson reminder job.

Usage:
    uv run python -m app.jobs.reminders
"""

from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Booking, Entry, Notice, now
from app.modules.licences.rules import expiry_alert_level
from app.modules.notifications.email import send_due_emails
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


def enqueue_licence_alerts(db: Session, *, clock_now: datetime | None = None) -> int:
    """Warn at 30, 7 and 1 days, and once after expiry, unless the test is passed."""
    today = (clock_now or now()).astimezone(IST).date()
    existing = {row.dedupe for row in db.scalars(select(Notice))}
    created = 0
    for case in db.scalars(select(Entry).where(Entry.kind == "licence")):
        raw = case.data.get("expires_on")
        if not raw or not case.learner_id or case.data.get("stage") == "passed":
            continue
        expires_on = date.fromisoformat(str(raw))
        level = expiry_alert_level(expires_on, today=today)
        dedupe = f"licence:{case.id}:{raw}:{level}"
        if level is None or dedupe in existing:
            continue
        verb = "expired" if level == "expired" else "expires"
        db.add(
            Notice(
                learner_id=case.learner_id,
                dedupe=dedupe,
                message=f"Your learner's licence {verb} on {expires_on:%d %b %Y}. "
                "Ask reception about your test date.",
                status="pending",
            )
        )
        existing.add(dedupe)
        created += 1
    db.flush()
    return created


def enqueue_due_notices(db: Session) -> None:
    """Queue everything now due. Safe to call often and from parallel requests."""
    bind = getattr(db, "bind", None)
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("select pg_advisory_xact_lock(hashtextextended('due-notices',0))"))
    enqueue_lesson_reminders(db)
    enqueue_licence_alerts(db)
    db.commit()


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
            count = enqueue_lesson_reminders(session) + enqueue_licence_alerts(session)
            session.commit()
            print(f"Queued {count} reminder notification(s).")
            print(f"Sent {send_due_emails(session, settings)} reminder email(s).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
