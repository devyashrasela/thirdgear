"""Notification storage, lease/claim, and acknowledgement services."""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Notice, now, public
from app.security import get, require


def list_notifications(
    db: Session,
    *,
    learner_id: str | None = None,
) -> list[dict[str, object]]:
    """Return notifications scoped to a learner, or all if learner_id is None."""
    stmt = select(Notice)
    if learner_id is not None:
        stmt = stmt.where(Notice.learner_id == learner_id)
    rows = db.scalars(stmt.order_by(Notice.created_at))
    return [public(row) for row in rows]


def mark_notification_read(
    db: Session,
    *,
    notification_id: str,
    user,
) -> dict[str, object]:
    """Mark a notification as read; learners may only mark their own."""
    row = get(db, Notice, notification_id, lock=True)
    require(
        user.role in ("owner", "receptionist")
        or (user.role == "learner" and user.learner_id == row.learner_id)
    )
    row.status = "read"
    row.lease_until = None
    db.commit()
    return public(row)


def claim_notifications(
    db: Session,
    *,
    limit: int = 20,
    lease_seconds: int = 60,
    clock_now: datetime | None = None,
    recipients: dict[str, str] | None = None,
) -> list[dict[str, object]]:
    """Lease pending or expired-lease notifications for Telegram delivery.

    With ``recipients``, notices for learners who have no chat linked are left
    pending instead of being leased with nowhere to go.
    """
    current = clock_now if clock_now is not None else now()
    lease_until = current + timedelta(seconds=lease_seconds)

    waiting = [
        row
        for row in db.scalars(
            select(Notice)
            .where(Notice.status.in_(("pending", "leased")))
            .order_by(Notice.created_at)
        )
        if (recipients is None or row.learner_id in recipients)
        and (
            row.status == "pending"
            or (row.status == "leased" and row.lease_until is not None and row.lease_until <= current)
        )
    ]
    candidates = waiting[:limit]

    leased: list[dict[str, object]] = []
    for row in candidates:
        row.status = "leased"
        row.lease_until = lease_until
        leased.append({**public(row), "external": (recipients or {}).get(row.learner_id)})
    db.commit()
    return leased


def ack_notification(
    db: Session,
    *,
    notification_id: str,
    delivered: bool,
) -> dict[str, object]:
    """Acknowledge delivery outcome for a leased notification.

    Failed deliveries release the lease back to `pending` so the worker retries.
    """
    row = get(db, Notice, notification_id, lock=True)
    require(
        row.status in ("leased", "pending", "delivered"),
        409,
        "INVALID_STATE",
        "Notification cannot be acknowledged in its current state.",
    )
    if delivered:
        row.status = "delivered"
        row.lease_until = None
    elif row.status != "delivered":
        row.status = "pending"
        row.lease_until = None
    db.commit()
    return public(row)
