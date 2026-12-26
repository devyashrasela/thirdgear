"""Alerts for staff. `notifications` rows can only address learners, so these live in entries."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Booking, Entry, Instructor, User, now

KIND = "staff_alert"
SHOWN_FOR = timedelta(days=14)


def office_ids(db: Session) -> list[str]:
    return [u.id for u in db.scalars(select(User)) if u.active and u.role in ("owner", "receptionist")]


def sent_alerts(db: Session) -> list[Entry]:
    return list(db.scalars(select(Entry).where(Entry.kind == KIND)))


def alert(
    db: Session,
    *,
    user_ids,
    dedupe: str,
    message: str,
    vehicle_id: str | None = None,
    author: str = "system",
    sent: list[Entry] | None = None,
) -> int:
    """Tell each user once per dedupe key. The caller commits.

    Pass `sent` (from `sent_alerts`) when raising several, to read them once.
    """
    told = {
        e.data["to"]
        for e in (sent_alerts(db) if sent is None else sent)
        if e.data["dedupe"] == dedupe
    }
    added = 0
    for user_id in dict.fromkeys(user_ids):
        if user_id in told:
            continue
        tell(db, user_id, dedupe=dedupe, message=message, vehicle_id=vehicle_id, author=author)
        added += 1
    return added


def tell(
    db: Session,
    user_id: str | None,
    *,
    dedupe: str,
    message: str,
    vehicle_id: str | None = None,
    author: str = "system",
) -> None:
    """Tell one user something that can only happen once. No login means nobody to tell."""
    if user_id:
        db.add(
            Entry(
                kind=KIND,
                vehicle_id=vehicle_id,
                author=author,
                data={"to": user_id, "dedupe": dedupe, "message": message},
            )
        )


def booking_changed(db: Session, row: Booking, message: str, *, by=None, also: str | None = None):
    """Tell the lesson's instructor, one it was taken from, and the office.

    Whoever made the change is left out, and the office only hears of changes made
    by others. No learner details are included, as these are emailed.
    """
    told = {t.user_id for i in (row.instructor_id, also) if i and (t := db.get(Instructor, i))}
    if by is not None and by.role not in ("owner", "receptionist"):
        told |= set(office_ids(db))
    for user_id in told - {None, by.id if by is not None else None}:
        tell(db, user_id, dedupe=f"booking:{row.id}:{row.version}", message=message)


def alerts_for(db: Session, user_id: str) -> list[dict[str, object]]:
    since = now() - SHOWN_FOR
    mine = [
        e
        for e in db.scalars(select(Entry).where(Entry.kind == KIND))
        if e.data["to"] == user_id and e.created_at >= since
    ]
    mine.sort(key=lambda e: (e.created_at, e.id), reverse=True)
    return [
        {
            "id": e.id,
            "vehicle_id": e.vehicle_id,
            "message": e.data["message"],
            "created_at": e.created_at,
        }
        for e in mine
    ]
