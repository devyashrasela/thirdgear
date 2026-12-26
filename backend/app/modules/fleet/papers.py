"""Vehicle papers, due dates and cost dates, kept in the entries table."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entry, Vehicle

# Not imported from scheduling, whose package imports this module.
IST = ZoneInfo("Asia/Kolkata")
KIND = "vehicle_papers"
# This many breakdowns in the period marks a car as repeatedly failing.
REPEAT_BREAKDOWNS = 2
FIELDS = (
    "puc_due",
    "fitness_due",
    "permit_due",
    "policy_number",
    "registration_number",
    "dual_controls",
)
# A car may not carry a learner on a day one of these has lapsed.
LEGAL = (
    ("PUC", "puc_due"),
    ("Fitness certificate", "fitness_due"),
    ("Permit", "permit_due"),
)


def all_papers(db: Session) -> dict[str, dict]:
    return {e.vehicle_id: e.data for e in db.scalars(select(Entry).where(Entry.kind == KIND))}


def save_papers(db: Session, vehicle_id: str, updates: dict, author: str) -> None:
    """Merge the supplied fields. The caller holds the vehicle lock and commits."""
    row = db.scalar(select(Entry).where(Entry.kind == KIND, Entry.vehicle_id == vehicle_id))
    values = {k: str(v) if isinstance(v, date) else v for k, v in updates.items()}
    if row is None:
        db.add(Entry(kind=KIND, vehicle_id=vehicle_id, author=author, data=values))
    else:
        row.data = {**row.data, **values}


def due_dates(car: Vehicle, papers: dict) -> list[tuple[str, date]]:
    dates = [("Insurance", car.insurance_due), ("Service", car.service_due)]
    dates += [
        (what, date.fromisoformat(papers[field]))
        for what, field in LEGAL
        if papers.get(field)
    ]
    return [(what, due) for what, due in dates if due]


def entry_day(entry: Entry) -> date:
    """The day a cost, fine or breakdown happened, which may be before it was typed in."""
    raw = entry.data.get("occurred_at")
    when = datetime.fromisoformat(raw) if raw else entry.created_at
    if when.tzinfo is None:
        when = when.replace(tzinfo=IST)
    return when.astimezone(IST).date()
