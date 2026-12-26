"""Email delivery of reminder notices over SMTP. Does nothing until SMTP is configured."""

import logging
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Action, Booking, Entry, Notice, User, now
from app.modules.licences.rules import licence_reminder
from app.modules.notifications.staff import KIND as STAFF_ALERT
from app.modules.scheduling.rules import IST

logger = logging.getLogger(__name__)

# Reminders, licence expiry, broken-down cars and automatic bookings. Changes to one
# booking are emailed too: see `_booking_change`.
REMINDER_PREFIXES = ("reminder:", "licence:", "breakdown:", "schedule:")
# Older notices stay unsent, so switching email on does not flush a backlog.
MAX_AGE = timedelta(hours=24)
# A licence alert stays worth sending while its warning tier still applies, so a
# longer mail outage does not lose it.
LICENCE_MAX_AGE = timedelta(days=30)


def email_configured(settings: Settings) -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def send_email(settings: Settings, to: str, subject: str, body: str) -> None:
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    implicit_tls = settings.smtp_port == 465
    connect = smtplib.SMTP_SSL if implicit_tls else smtplib.SMTP
    with connect(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        if not implicit_tls:
            server.starttls()
        if settings.smtp_username and settings.smtp_password:
            server.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        server.send_message(message)


def _booking_change(dedupe: str) -> tuple[str, str] | None:
    """(booking id, version) for a `<booking>:<version>:<status>` notice worth emailing."""
    parts = dedupe.split(":")
    if len(parts) == 3 and parts[2] in (
        "scheduled",
        "needs_reassignment",
        "cancelled",
        "late_cancelled",
    ):
        return parts[0], parts[1]
    return None


def _still_current(db: Session, notice: Notice) -> bool:
    """Skip a lesson since moved, cancelled or started, and an outdated licence warning."""
    if notice.dedupe.startswith("licence:"):
        _, case_id, expires_on, level = notice.dedupe.split(":")
        case = db.get(Entry, case_id)
        today = datetime.now(IST).date()
        return bool(
            case
            and case.data.get("expires_on") == expires_on
            and licence_reminder(case.data, today=today)["alert_level"] == level
        )
    if notice.dedupe.startswith("breakdown:"):
        _, booking_id, version = notice.dedupe.split(":")
        booking = db.get(Booking, booking_id)
        return bool(
            booking
            and booking.status in ("scheduled", "needs_reassignment")
            and str(booking.version) == version
            and booking.ends_at > now()
        )
    if change := _booking_change(notice.dedupe):
        booking = db.get(Booking, change[0])
        return bool(booking and str(booking.version) == change[1])
    if not notice.dedupe.startswith("reminder:"):
        return True
    _, booking_id, version = notice.dedupe.split(":")
    booking = db.get(Booking, booking_id)
    return bool(
        booking
        and booking.status == "scheduled"
        and str(booking.version) == version
        and booking.starts_at > now()
    )


def send_due_emails(db: Session, settings: Settings) -> int:
    """Email each new reminder to the learner's login address, once. Returns the number sent."""
    if not email_configured(settings):
        return 0
    addresses = {
        user.learner_id: user.email
        for user in db.scalars(select(User).where(User.role == "learner"))
        if user.active and user.learner_id
    }
    claimed = set(db.scalars(select(Action.scope).where(Action.digest == "email")))
    current = now()
    due = [
        (notice.id, addresses[notice.learner_id], notice.message)
        for notice in db.scalars(select(Notice))
        if (notice.dedupe.startswith(REMINDER_PREFIXES) or _booking_change(notice.dedupe))
        and notice.created_at
        >= current - (LICENCE_MAX_AGE if notice.dedupe.startswith("licence:") else MAX_AGE)
        and notice.learner_id in addresses
        and f"email:{notice.id}" not in claimed
        and _still_current(db, notice)
    ]
    for entry in db.scalars(select(Entry).where(Entry.kind == STAFF_ALERT)):
        if entry.created_at < current - MAX_AGE or f"email:{entry.id}" in claimed:
            continue
        user = db.get(User, entry.data["to"])
        if user and user.active:
            due.append((entry.id, user.email, entry.data["message"]))
    sent = 0
    for notice_id, address, message in due:
        # The unique scope is claimed before sending, so parallel runs never send twice.
        claim = Action(scope=f"email:{notice_id}", digest="email", result={})
        db.add(claim)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        try:
            send_email(
                settings,
                address,
                "ThirdGear driving school update",
                message,
            )
        except (OSError, smtplib.SMTPException) as exc:
            # Release the claim so the next run retries. The address is kept out of logs.
            logger.warning("Reminder email not sent (%s).", type(exc).__name__)
            db.delete(claim)
            db.commit()
            continue
        sent += 1
    return sent
