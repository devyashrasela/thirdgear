"""When a learner wants lessons, and with whom.

One `entries` row per learner, so no migration is needed. Callers own the commit.
"""

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Entry, Learner
from app.modules.scheduling.rules import OPERATING_END, OPERATING_START, ShiftWindow
from app.security import get

KIND = "schedule_preference"
# The longest course lesson; a shorter window could never be booked.
MIN_WINDOW_MINUTES = 60
FIRST = f"{OPERATING_START:%H:%M}"
LAST = f"{OPERATING_END:%H:%M}"


def _minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


class LessonPreferences(BaseModel):
    # Monday is 0, as in date.weekday().
    days: list[int] = Field(default_factory=list, max_length=7)
    time_from: str = FIRST
    time_to: str = LAST
    lessons_per_week: int = Field(default=3, ge=1, le=7)
    woman_instructor: bool = False
    # Pick the learner up from their saved address on automatically booked lessons.
    pickup: bool = False
    auto_schedule: bool = False

    @field_validator("days")
    @classmethod
    def known_days(cls, value: list[int]) -> list[int]:
        if any(day not in range(7) for day in value):
            raise ValueError("Days run from 0 (Monday) to 6 (Sunday).")
        return sorted(set(value))

    @model_validator(mode="after")
    def usable(self) -> "LessonPreferences":
        ShiftWindow(start=self.time_from, end=self.time_to)
        if self.time_from < FIRST or self.time_to > LAST:
            raise ValueError(f"Lessons run from {FIRST} to {LAST}.")
        if _minutes(self.time_to) - _minutes(self.time_from) < MIN_WINDOW_MINUTES:
            raise ValueError("Allow at least one hour.")
        if self.days and self.lessons_per_week > len(self.days):
            raise ValueError("One lesson a day: choose more days or fewer lessons.")
        if self.auto_schedule and not self.days:
            raise ValueError("Choose the days before turning on automatic booking.")
        return self


def _entry(db: Session, learner_id: str) -> Entry | None:
    return db.scalar(select(Entry).where(Entry.kind == KIND, Entry.learner_id == learner_id))


def get_preferences(db: Session, learner_id: str) -> dict[str, object] | None:
    """The saved preferences, or None when the learner has never given any."""
    entry = _entry(db, learner_id)
    return dict(entry.data) if entry else None


def save_preferences(
    db: Session, learner_id: str, preferences: LessonPreferences, *, author: str
) -> dict[str, object]:
    # The learner lock stops two first saves from making two rows.
    get(db, Learner, learner_id, lock=True)
    data = preferences.model_dump()
    entry = _entry(db, learner_id)
    if entry:
        entry.data = data
        entry.author = author
    else:
        db.add(Entry(kind=KIND, learner_id=learner_id, author=author, data=data))
    db.flush()
    return data


def wants_woman(db: Session, learner_id: str) -> bool:
    saved = get_preferences(db, learner_id)
    return bool(saved and saved.get("woman_instructor"))


def instructor_gender(db: Session, learner_id: str, requested: str | None) -> str | None:
    """The gender filter for a slot search. Silence means the saved choice; "any" lifts it."""
    if requested == "any":
        return None
    if requested:
        return requested
    return "female" if wants_woman(db, learner_id) else None
