"""Email delivery of reminder notices over SMTP. Does nothing until SMTP is configured."""

import logging
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.settings import Settings
from app.models import Action, Booking, Notice, User, now

logger = logging.getLogger(__name__)

# Lesson reminders and licence expiry alerts; other notices are not emailed.
REMINDER_PREFIXES = ("reminder:", "licence:")
# Older notices stay unsent, so switching email on does not flush a backlog.
MAX_AGE = timedelta(hours=24)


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


def _still_current(db: Session, notice: Notice) -> bool:
    """A reminder for a lesson since moved, cancelled or started is not worth sending."""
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
    cutoff = now() - MAX_AGE
    due = [
        notice
        for notice in db.scalars(select(Notice))
        if notice.dedupe.startswith(REMINDER_PREFIXES)
        and notice.created_at >= cutoff
        and notice.learner_id in addresses
        and f"email:{notice.id}" not in claimed
        and _still_current(db, notice)
    ]
    sent = 0
    for notice in due:
        # The unique scope is claimed before sending, so parallel runs never send twice.
        claim = Action(scope=f"email:{notice.id}", digest="email", result={})
        db.add(claim)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        try:
            send_email(
                settings,
                addresses[notice.learner_id],
                "ThirdGear driving school reminder",
                notice.message,
            )
        except (OSError, smtplib.SMTPException) as exc:
            # Release the claim so the next run retries. The address is kept out of logs.
            logger.warning("Reminder email not sent (%s).", type(exc).__name__)
            db.delete(claim)
            db.commit()
            continue
        sent += 1
    return sent
