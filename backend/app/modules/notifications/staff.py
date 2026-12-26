"""Alerts for staff. `notifications` rows can only address learners, so these live in entries."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entry, User, now

KIND = "staff_alert"
SHOWN_FOR = timedelta(days=14)


def office_ids(db: Session) -> list[str]:
    return [u.id for u in db.scalars(select(User)) if u.active and u.role in ("owner", "receptionist")]


def alert(
    db: Session,
    *,
    user_ids,
    dedupe: str,
    message: str,
    vehicle_id: str | None = None,
    author: str = "system",
) -> int:
    """Tell each user once per dedupe key. The caller commits."""
    told = {
        e.data["to"]
        for e in db.scalars(select(Entry).where(Entry.kind == KIND))
        if e.data["dedupe"] == dedupe
    }
    added = 0
    for user_id in dict.fromkeys(user_ids):
        if user_id in told:
            continue
        db.add(
            Entry(
                kind=KIND,
                vehicle_id=vehicle_id,
                author=author,
                data={"to": user_id, "dedupe": dedupe, "message": message},
            )
        )
        added += 1
    return added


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
