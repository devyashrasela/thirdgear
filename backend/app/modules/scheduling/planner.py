"""The timetable algorithm. Pure Python: no database, no clock of its own.

Greedy and round robin. Every learner gets one lesson per round, so the earliest
enrolments cannot take all the good times. Busy time is one integer per resource
per day, one bit per 15 minutes, so a clash check is a single AND.

Cost: O(B + L*D*T*(I+V)) for B existing bookings, L learners, D days, T start
times a day, I instructors and V vehicles.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.modules.scheduling.rules import (
    IST,
    SLOT_STEP_MINUTES,
    InstructorCandidate,
    TimeInterval,
    VehicleCandidate,
)

STEP = SLOT_STEP_MINUTES


def minutes(value: str) -> int:
    hours, mins = value.split(":")
    return int(hours) * 60 + int(mins)


def bits(start: int, end: int) -> int:
    """The 15-minute units touched by [start, end) in minutes after midnight."""
    first, last = start // STEP, -(-end // STEP)
    return ((1 << (last - first)) - 1) << first if last > first else 0


class Busy:
    """Occupied units per (resource id, IST date)."""

    def __init__(self) -> None:
        self._days: dict[tuple[str, date], int] = {}

    def add(self, resource: str, interval: TimeInterval, days: Sequence[date]) -> None:
        start = interval.starts_at.astimezone(IST)
        end = interval.ends_at.astimezone(IST)
        for day in days:
            if not start.date() <= day <= end.date():
                continue
            low = start.hour * 60 + start.minute if day == start.date() else 0
            high = end.hour * 60 + end.minute if day == end.date() else 24 * 60
            self.mark(resource, day, bits(low, high))

    def mark(self, resource: str, day: date, mask: int) -> None:
        self._days[resource, day] = self._days.get((resource, day), 0) | mask

    def free(self, resource: str, day: date, mask: int) -> bool:
        return not self._days.get((resource, day), 0) & mask


@dataclass
class Request:
    """One learner's course and what they asked for. `plan` updates the counters."""

    learner_id: str
    enrollment_id: str
    lesson_minutes: int
    vehicle_class: str
    weekdays: frozenset[int]
    time_from: int
    time_to: int
    per_week: int
    woman_only: bool
    remaining: int
    # Days that already have a booking of any status, so a cancelled lesson stays cancelled.
    taken_days: set[date]
    week_counts: Counter
    usual_instructor: str | None = None
    usual_vehicle: str | None = None
    usual_start: int | None = None


@dataclass(frozen=True)
class Planned:
    learner_id: str
    enrollment_id: str
    starts_at: datetime
    ends_at: datetime
    instructor_id: str
    vehicle_id: str


@dataclass(frozen=True)
class Unplaced:
    learner_id: str
    missing: int


def week_of(day: date) -> tuple[int, int]:
    return day.isocalendar()[:2]


def _open_days(request: Request, days: Sequence[date]) -> list[date]:
    return [
        day
        for day in days
        if day.weekday() in request.weekdays
        and day not in request.taken_days
        and request.week_counts[week_of(day)] < request.per_week
    ]


def _wanted(request: Request, days: Sequence[date]) -> int:
    """How many lessons this run should add for the learner."""
    open_in_week = Counter(week_of(day) for day in _open_days(request, days))
    wanted = sum(
        min(count, request.per_week - request.week_counts[week])
        for week, count in open_in_week.items()
    )
    return min(wanted, request.remaining)


def _spread_order(request: Request, days: Sequence[date]) -> list[date]:
    """Days furthest from the learner's other lessons come first."""
    return sorted(
        _open_days(request, days),
        key=lambda day: (
            -min((abs((day - other).days) for other in request.taken_days), default=99),
            day,
        ),
    )


def plan(
    *,
    requests: Sequence[Request],
    days: Sequence[date],
    instructors: Sequence[InstructorCandidate],
    vehicles: Sequence[VehicleCandidate],
    booked: Iterable[tuple[str, str, str, TimeInterval]],
    blocked: Iterable[tuple[str, TimeInterval]],
    now: datetime,
) -> tuple[list[Planned], list[Unplaced]]:
    """Fill `days` with lessons. `booked` is (learner, instructor, vehicle, interval)."""
    busy = Busy()
    load: Counter = Counter()
    for learner_id, instructor_id, vehicle_id, interval in booked:
        for resource in (learner_id, instructor_id, vehicle_id):
            busy.add(resource, interval, days)
        day = interval.starts_at.astimezone(IST).date()
        load[instructor_id, day] += 1
        load[vehicle_id, day] += 1
    for resource, interval in blocked:
        busy.add(resource, interval, days)

    # Units each instructor is on shift for. A lesson must fit inside one shift.
    shifts = {
        teacher.id: [(minutes(s.start), minutes(s.end)) for s in teacher.shifts]
        for teacher in instructors
    }
    cars: dict[str, list[VehicleCandidate]] = {}
    for vehicle in sorted(vehicles, key=lambda v: (len(v.label), v.label, v.id)):
        if vehicle.status == "available":
            cars.setdefault(vehicle.vehicle_class, []).append(vehicle)
    # "No room" is remembered per day and request shape, so a full day is searched once.
    full: set[tuple] = set()

    def place(request: Request, day: date) -> Planned | None:
        shape = (
            day,
            request.lesson_minutes,
            request.vehicle_class,
            request.woman_only,
            request.time_from,
            request.time_to,
        )
        if shape in full:
            return None
        teachers = sorted(
            (
                t
                for t in instructors
                if t.qualification in ("both", request.vehicle_class)
                and day not in t.absent_dates
                and (not request.woman_only or t.gender == "female")
            ),
            key=lambda t: (t.id != request.usual_instructor, load[t.id, day], t.name, t.id),
        )
        pool = sorted(
            cars.get(request.vehicle_class, ()),
            key=lambda v: (v.id != request.usual_vehicle, load[v.id, day]),
        )
        length = request.lesson_minutes
        first = -(-request.time_from // STEP) * STEP
        starts = range(first, request.time_to - length + 1, STEP)
        target = request.usual_start if request.usual_start is not None else first
        for start in sorted(starts, key=lambda s: (abs(s - target), s)):
            begins = datetime(day.year, day.month, day.day, start // 60, start % 60, tzinfo=IST)
            if begins <= now:
                continue
            mask = bits(start, start + length)
            if not busy.free(request.learner_id, day, mask):
                continue
            teacher = next(
                (
                    t
                    for t in teachers
                    if busy.free(t.id, day, mask)
                    and any(low <= start and start + length <= high for low, high in shifts[t.id])
                ),
                None,
            )
            if teacher is None:
                continue
            vehicle = next((v for v in pool if busy.free(v.id, day, mask)), None)
            if vehicle is None:
                continue
            for resource in (request.learner_id, teacher.id, vehicle.id):
                busy.mark(resource, day, mask)
            load[teacher.id, day] += 1
            load[vehicle.id, day] += 1
            request.usual_instructor = teacher.id
            request.usual_vehicle = vehicle.id
            request.usual_start = start
            return Planned(
                learner_id=request.learner_id,
                enrollment_id=request.enrollment_id,
                starts_at=begins,
                ends_at=begins + timedelta(minutes=length),
                instructor_id=teacher.id,
                vehicle_id=vehicle.id,
            )
        # Only this learner's own bookings could make another same-shaped search succeed,
        # and they have none on an open day.
        full.add(shape)
        return None

    planned: list[Planned] = []
    wanted = {id(r): _wanted(r, days) for r in requests}
    waiting = [r for r in requests if wanted[id(r)] > 0]
    while waiting:
        still = []
        for request in waiting:
            for day in _spread_order(request, days):
                lesson = place(request, day)
                if lesson:
                    planned.append(lesson)
                    request.taken_days.add(day)
                    request.week_counts[week_of(day)] += 1
                    request.remaining -= 1
                    wanted[id(request)] -= 1
                    if wanted[id(request)] > 0:
                        still.append(request)
                    break
        waiting = still

    missing = [Unplaced(r.learner_id, wanted[id(r)]) for r in requests if wanted[id(r)] > 0]
    return planned, missing
