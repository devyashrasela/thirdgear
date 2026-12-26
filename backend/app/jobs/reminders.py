"""Idempotent lesson reminder job.

Usage:
    uv run python -m app.jobs.reminders
"""

from datetime import date, datetime, timedelta

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Booking, Entry, Notice, Vehicle, now
from app.modules.fleet.papers import all_papers, due_dates
from app.modules.licences.rules import expiry_alert_level, licence_reminder
from app.modules.notifications.email import send_due_emails
from app.modules.notifications.staff import alert, office_ids, sent_alerts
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

    upcoming = [
        booking
        for booking in db.scalars(select(Booking).where(Booking.status == "scheduled"))
        if current < booking.starts_at <= cutoff
    ]

    existing_keys = _queued(db, [f"reminder:{b.id}:{b.version}" for b in upcoming])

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


def _queued(db: Session, keys: list[str]) -> set[str]:
    """Which of these notices already exist, without loading the whole table."""
    if not keys:
        return set()
    return {row.dedupe for row in db.scalars(select(Notice).where(Notice.dedupe.in_(keys)))}


def enqueue_licence_alerts(db: Session, *, clock_now: datetime | None = None) -> int:
    """Warn at 30, 7 and 1 days, and once after expiry, unless the test is passed."""
    today = (clock_now or now()).astimezone(IST).date()
    due = []
    for case in db.scalars(select(Entry).where(Entry.kind == "licence")):
        level = licence_reminder(case.data, today=today)["alert_level"]
        if level and case.learner_id:
            due.append((case, level, f"licence:{case.id}:{case.data['expires_on']}:{level}"))
    existing = _queued(db, [dedupe for _, _, dedupe in due])
    created = 0
    for case, level, dedupe in due:
        if dedupe in existing:
            continue
        expires_on = date.fromisoformat(str(case.data["expires_on"]))
        verb, advice = (
            ("expired", "applying again")
            if level == "expired"
            else ("expires", "your test date")
        )
        db.add(
            Notice(
                learner_id=case.learner_id,
                dedupe=dedupe,
                message=f"Your learner's licence {verb} on {expires_on:%d %b %Y}. "
                f"Ask reception about {advice}.",
                status="pending",
            )
        )
        existing.add(dedupe)
        created += 1
    db.flush()
    return created


def enqueue_vehicle_alerts(db: Session, *, clock_now: datetime | None = None) -> int:
    """Alert the office 30, 7 and 1 days before a vehicle date, and once after it."""
    today = (clock_now or now()).astimezone(IST).date()
    papers = all_papers(db)
    office = sent = None
    created = 0
    for car in db.scalars(select(Vehicle)):
        for what, due in due_dates(car, papers.get(car.id, {})):
            level = expiry_alert_level(due, today=today)
            if level is None:
                continue
            office = office_ids(db) if office is None else office
            sent = sent_alerts(db) if sent is None else sent
            state = (
                "is overdue since" if level == "expired"
                else "is due today, on" if due == today
                else "is due on"
            )
            blocked = " The vehicle cannot be booked until the date is updated."
            created += alert(
                db,
                user_ids=office,
                dedupe=f"vehicle-due:{car.id}:{what}:{due}:{level}",
                message=f"{car.label}: {what} {state} {due:%d %b %Y}."
                + (blocked if level == "expired" else ""),
                vehicle_id=car.id,
                sent=sent,
            )
    db.flush()
    return created


def enqueue_due_notices(db: Session) -> None:
    """Queue everything now due. Safe to call often and from parallel requests."""
    bind = getattr(db, "bind", None)
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("select pg_advisory_xact_lock(hashtextextended('due-notices',0))"))
    enqueue_lesson_reminders(db)
    enqueue_licence_alerts(db)
    enqueue_vehicle_alerts(db)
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
            count += enqueue_vehicle_alerts(session)
            session.commit()
            print(f"Queued {count} reminder notification(s).")
            print(f"Sent {send_due_emails(session, settings)} reminder email(s).")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
