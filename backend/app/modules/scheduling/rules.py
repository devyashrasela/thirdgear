"""Pure Python scheduling rules for ThirdGear (B01).

No database, FastAPI, or ORM dependencies. All instants must be timezone-aware;
operating hours and shift windows are evaluated in Asia/Kolkata (IST).
Intervals are half-open: [starts_at, ends_at).
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
OPERATING_START = time(6, 0)
OPERATING_END = time(20, 0)
CANCELLATION_PENALTY_MINUTES = 180
SLOT_STEP_MINUTES = 15
ACTIVE_BOOKING_STATUSES = frozenset({"scheduled", "in_progress", "needs_reassignment"})
# Notes can be saved before a lesson ends; its people and car stay busy until it does.
OCCUPYING_BOOKING_STATUSES = ACTIVE_BOOKING_STATUSES | {"complete"}


def ensure_aware(value: datetime) -> datetime:
    """Return value if it is timezone-aware, otherwise raise ValueError."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamps must be timezone-aware.")
    return value


def to_ist(value: datetime) -> datetime:
    """Convert a timezone-aware timestamp to Asia/Kolkata."""
    return ensure_aware(value).astimezone(IST)


def _parse_hhmm(value: str) -> time:
    parts = value.split(":")
    if len(parts) != 2 or not all(p.isdigit() and len(p) == 2 for p in parts):
        raise ValueError(f"Invalid HH:MM time string: {value!r}")
    hour, minute = int(parts[0]), int(parts[1])
    return time(hour=hour, minute=minute)


@dataclass(frozen=True)
class TimeInterval:
    """Half-open timezone-aware interval [starts_at, ends_at)."""

    starts_at: datetime
    ends_at: datetime

    def __post_init__(self) -> None:
        ensure_aware(self.starts_at)
        ensure_aware(self.ends_at)
        if self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be strictly after starts_at.")


@dataclass(frozen=True)
class ShiftWindow:
    """Instructor working window in IST local HH:MM strings."""

    start: str
    end: str

    def __post_init__(self) -> None:
        if _parse_hhmm(self.start) >= _parse_hhmm(self.end):
            raise ValueError("Shift start must be before shift end.")


@dataclass(frozen=True)
class InstructorCandidate:
    """Plain instructor data used for pure availability checks."""

    id: str
    name: str
    qualification: str
    shifts: tuple[ShiftWindow, ...]
    gender: str | None = None
    absent_dates: frozenset[date] = frozenset()


@dataclass(frozen=True)
class VehicleCandidate:
    """Plain vehicle data used for pure availability checks."""

    id: str
    label: str
    vehicle_class: str
    status: str = "available"


@dataclass(frozen=True)
class ExistingBooking:
    """Plain booking record used for overlap checks."""

    interval: TimeInterval
    learner_id: str
    instructor_id: str
    vehicle_id: str
    status: str = "scheduled"


@dataclass(frozen=True)
class CandidateSlot:
    """Available lesson slot returned by generate_slots."""

    slot_id: str
    starts_at: datetime
    ends_at: datetime
    instructor_id: str
    instructor_name: str
    vehicle_id: str
    vehicle_label: str
    usual_instructor: bool = False


def validate_duration(
    starts_at: datetime,
    ends_at: datetime,
    expected_minutes: int | None = None,
) -> int:
    """Validate interval ordering and optional exact duration in minutes.

    Returns the duration in whole minutes.
    """
    interval = TimeInterval(starts_at=starts_at, ends_at=ends_at)
    delta = interval.ends_at - interval.starts_at
    total_seconds = delta.total_seconds()
    if total_seconds % 60 != 0:
        raise ValueError("Duration must be a whole number of minutes.")
    minutes = int(total_seconds // 60)
    if expected_minutes is not None:
        if expected_minutes <= 0:
            raise ValueError("expected_minutes must be positive.")
        if minutes != expected_minutes:
            raise ValueError(
                f"Expected duration of {expected_minutes} minutes, got {minutes}."
            )
    return minutes


def is_within_operating_hours(starts_at: datetime, ends_at: datetime) -> bool:
    """Return True if [starts_at, ends_at) lies within 06:00-20:00 IST on one day."""
    start_ist = to_ist(starts_at)
    end_ist = to_ist(ends_at)
    if end_ist <= start_ist or start_ist.date() != end_ist.date():
        return False
    return (
        OPERATING_START <= start_ist.time()
        and end_ist.time() <= OPERATING_END
    )


def intervals_overlap(first: TimeInterval, second: TimeInterval) -> bool:
    """Return True if two half-open intervals [start, end) intersect.

    Adjacent intervals where first.ends_at == second.starts_at return False.
    """
    return first.starts_at < second.ends_at and second.starts_at < first.ends_at


def has_resource_conflict(
    candidate: TimeInterval,
    existing: Iterable[ExistingBooking],
    *,
    learner_id: str | None = None,
    instructor_id: str | None = None,
    vehicle_id: str | None = None,
    active_statuses: AbstractSet[str] = OCCUPYING_BOOKING_STATUSES,
) -> bool:
    """Return True if candidate overlaps any booking that occupies the given resources."""
    for booking in existing:
        if booking.status not in active_statuses:
            continue
        if not intervals_overlap(candidate, booking.interval):
            continue
        if learner_id is not None and booking.learner_id == learner_id:
            return True
        if instructor_id is not None and booking.instructor_id == instructor_id:
            return True
        if vehicle_id is not None and booking.vehicle_id == vehicle_id:
            return True
    return False


# Charged for every lesson booked beyond the course entitlement.
EXTRA_LESSON_PAISE = 45_000


def extra_lesson_price(*, course_fee_paise: int, course_lessons: int) -> int:
    """A course sold one lesson at a time (Refresher) repeats at its own price."""
    return course_fee_paise if course_lessons == 1 else EXTRA_LESSON_PAISE


def cancellation_credit_cost(
    starts_at: datetime,
    *,
    at: datetime,
    kind: str = "lesson",
    status: str = "scheduled",
    staff_disruption: bool = False,
) -> int:
    """Return the credit cost (0 or 1) for cancelling a booking at timestamp `at`.

    - Staff disruptions and bookings marked `needs_reassignment` never cost a credit.
    - Non-lesson bookings (e.g. trial or test reservation) never cost a credit.
    - Strictly inside 180 minutes before `starts_at` costs 1 credit.
    - Exactly 180 minutes or more before `starts_at` costs 0 credits.
    """
    start = ensure_aware(starts_at)
    now_ts = ensure_aware(at)
    if staff_disruption or status == "needs_reassignment" or kind != "lesson":
        return 0
    return int((start - now_ts) < timedelta(minutes=CANCELLATION_PENALTY_MINUTES))


def can_learner_reschedule(
    starts_at: datetime,
    *,
    at: datetime,
    status: str = "scheduled",
) -> bool:
    """Return True if a learner may self-reschedule at timestamp `at`.

    Learners may move freely outside the 180-minute penalty window or when the
    booking is already awaiting reassignment due to staff disruption.
    """
    return (
        cancellation_credit_cost(starts_at, at=at, kind="lesson", status=status) == 0
    )


def shift_covers(
    shifts: Iterable[ShiftWindow],
    starts_at: datetime,
    ends_at: datetime,
) -> bool:
    """Return True if at least one IST shift window fully covers [starts_at, ends_at)."""
    start_ist = to_ist(starts_at)
    end_ist = to_ist(ends_at)
    if end_ist <= start_ist or start_ist.date() != end_ist.date():
        return False
    start_t = start_ist.time()
    end_t = end_ist.time()
    return any(
        _parse_hhmm(shift.start) <= start_t and end_t <= _parse_hhmm(shift.end)
        for shift in shifts
    )


def resource_is_eligible(
    instructor: InstructorCandidate,
    vehicle: VehicleCandidate,
    vehicle_class: str,
    starts_at: datetime,
    ends_at: datetime,
) -> bool:
    """Check static eligibility for an instructor + vehicle pair on an interval."""
    if not is_within_operating_hours(starts_at, ends_at):
        return False
    if vehicle.status != "available" or vehicle.vehicle_class != vehicle_class:
        return False
    if instructor.qualification not in ("both", vehicle_class):
        return False
    if to_ist(starts_at).date() in instructor.absent_dates:
        return False
    return shift_covers(instructor.shifts, starts_at, ends_at)


def rank_instructors(
    instructors: Iterable[InstructorCandidate],
    lessons_that_day: Mapping[str, int],
    preferred_id: str | None = None,
) -> list[InstructorCandidate]:
    """Order instructors for assignment.

    The learner's usual instructor comes first, so progress is not restarted with
    a stranger. Everyone else is ordered by the lessons they already have that
    day, which shares the work instead of filling one diary first.
    """
    return sorted(
        instructors,
        key=lambda item: (
            item.id != preferred_id,
            lessons_that_day.get(item.id, 0),
            item.name,
            item.id,
        ),
    )


def generate_slots(
    *,
    day: date,
    lesson_minutes: int,
    vehicle_class: str,
    learner_id: str,
    instructors: Sequence[InstructorCandidate],
    vehicles: Sequence[VehicleCandidate],
    existing_bookings: Sequence[ExistingBooking],
    now: datetime,
    earliest: time = OPERATING_START,
    latest: time = OPERATING_END,
    step_minutes: int = SLOT_STEP_MINUTES,
    gender_preference: str | None = None,
    limit: int = 60,
    blocked_intervals: Sequence[tuple[str, TimeInterval]] = (),
    preferred_instructor_id: str | None = None,
    preferred_vehicle_id: str | None = None,
    required_vehicle_id: str | None = None,
) -> list[CandidateSlot]:
    """Generate bookable IST slots for one day without mutating any state."""
    if lesson_minutes <= 0:
        raise ValueError("lesson_minutes must be positive.")
    if step_minutes <= 0:
        raise ValueError("step_minutes must be positive.")
    if limit <= 0:
        raise ValueError("limit must be positive.")

    now_ts = ensure_aware(now)
    window_start = max(earliest, OPERATING_START)
    window_end = min(latest, OPERATING_END)
    if window_end <= window_start:
        return []

    cursor = datetime.combine(day, window_start, tzinfo=IST)
    day_limit = datetime.combine(day, window_end, tzinfo=IST)
    duration = timedelta(minutes=lesson_minutes)
    step = timedelta(minutes=step_minutes)
    instructor_load: Counter[str] = Counter()
    vehicle_load: Counter[str] = Counter()
    for booking in existing_bookings:
        if (
            booking.status in ACTIVE_BOOKING_STATUSES
            and to_ist(booking.interval.starts_at).date() == day
        ):
            instructor_load[booking.instructor_id] += 1
            vehicle_load[booking.vehicle_id] += 1
    ordered_instructors = rank_instructors(
        instructors, instructor_load, preferred_instructor_id
    )
    ordered_vehicles = sorted(
        (
            v
            for v in vehicles
            if v.status == "available" and v.vehicle_class == vehicle_class
        ),
        key=lambda item: (
            item.id != preferred_vehicle_id,
            vehicle_load[item.id],
            item.label,
            item.id,
        ),
    )

    slots: list[CandidateSlot] = []
    while cursor + duration <= day_limit and len(slots) < limit:
        slot_end = cursor + duration
        candidate = TimeInterval(starts_at=cursor, ends_at=slot_end)
        if cursor > now_ts and not has_resource_conflict(
            candidate, existing_bookings, learner_id=learner_id
        ):
            # A driving test keeps to the practice car unless it is off road or blocked then.
            usable = [
                v
                for v in ordered_vehicles
                if v.id == required_vehicle_id
                and not any(
                    resource_id == v.id and intervals_overlap(candidate, blocked)
                    for resource_id, blocked in blocked_intervals
                )
            ] or ordered_vehicles
            found = False
            for instructor in ordered_instructors:
                if gender_preference and instructor.gender != gender_preference:
                    continue
                if has_resource_conflict(
                    candidate, existing_bookings, instructor_id=instructor.id
                ):
                    continue
                if any(
                    resource_id == instructor.id
                    and intervals_overlap(candidate, blocked)
                    for resource_id, blocked in blocked_intervals
                ):
                    continue
                for vehicle in usable:
                    if not resource_is_eligible(
                        instructor, vehicle, vehicle_class, cursor, slot_end
                    ):
                        continue
                    if has_resource_conflict(
                        candidate, existing_bookings, vehicle_id=vehicle.id
                    ):
                        continue
                    if any(
                        resource_id == vehicle.id
                        and intervals_overlap(candidate, blocked)
                        for resource_id, blocked in blocked_intervals
                    ):
                        continue
                    epoch = int(cursor.astimezone(timezone.utc).timestamp())
                    slots.append(
                        CandidateSlot(
                            slot_id=f"{epoch}.{instructor.id}.{vehicle.id}",
                            starts_at=cursor,
                            ends_at=slot_end,
                            instructor_id=instructor.id,
                            instructor_name=instructor.name,
                            vehicle_id=vehicle.id,
                            vehicle_label=vehicle.label,
                            usual_instructor=instructor.id == preferred_instructor_id,
                        )
                    )
                    found = True
                    break
                if found:
                    break
        cursor += step
    return slots
