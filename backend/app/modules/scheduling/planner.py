"""The timetable algorithm. Pure Python: no database, no clock of its own.

1. Repair lessons that lost their car or instructor, at the same time if possible.
2. Add new lessons in rounds, one per learner per round. In a round, learners with a
   test coming up go first, then those who have waited longest, then those with the
   fewest possible times. Each lesson takes the cheapest free slot (see `_best`).
3. When a learner has no free slot, move one lesson *planned in this run* to another
   time its owner accepts, and use the slot it leaves. Existing bookings never move.

Busy time is one integer per resource and day, one bit per 15 minutes, so a clash
check is a single AND. A search is O(D*T*I) for D days, T start times a day and I
instructors; `SEARCH_BUDGET` caps how many searches the moves in step 3 may cost.
"""

from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

from app.modules.scheduling.rules import (
    IST,
    OPERATING_END,
    OPERATING_START,
    SLOT_STEP_MINUTES,
    InstructorCandidate,
    TimeInterval,
    VehicleCandidate,
)

STEP = SLOT_STEP_MINUTES
OPENS = OPERATING_START.hour * 60
CLOSES = OPERATING_END.hour * 60

# Costs are in 15-minute steps: a new instructor is worth avoiding by up to two hours.
NEW_INSTRUCTOR = 8
NEW_VEHICLE = 2
NEXT_TO_ANOTHER_LESSON = 3
OTHER_DAY = 12
BUSY_HOUR = 6
WOMAN_NOT_ASKED_FOR = 3
OTHER_CLASS_NEEDS_THEM = 1
LESSON_ALREADY_THAT_DAY = 0.5

URGENT_TEST = timedelta(days=14)
SEARCH_BUDGET = 1500
MOVES_TRIED = (25, 5)


def minutes(value: str) -> int:
    hours, mins = value.split(":")
    return int(hours) * 60 + int(mins)


def bits(start: int, end: int) -> int:
    """The 15-minute units touched by [start, end) in minutes after midnight."""
    first, last = start // STEP, -(-end // STEP)
    return ((1 << (last - first)) - 1) << first if last > first else 0


def week_of(day: date) -> tuple[int, int]:
    return day.isocalendar()[:2]


class Busy:
    """Occupied units per (resource id, IST date)."""

    def __init__(self) -> None:
        self._days: dict[tuple[str, date], int] = {}

    def add(self, resource: str, interval: TimeInterval, days: Sequence[date], before=0) -> None:
        """Mark an interval, and `before` minutes of travel ahead of it."""
        start = interval.starts_at.astimezone(IST)
        end = interval.ends_at.astimezone(IST)
        first, last = start.date(), end.date()
        for day in days:
            if first <= day <= last:
                low = start.hour * 60 + start.minute - before if day == first else 0
                high = end.hour * 60 + end.minute if day == last else 24 * 60
                self.mark(resource, day, bits(max(low, 0), high))

    def mark(self, resource: str, day: date, mask: int) -> None:
        self._days[resource, day] = self._days.get((resource, day), 0) | mask

    def clear(self, resource: str, day: date, mask: int) -> None:
        self._days[resource, day] = self._days.get((resource, day), 0) & ~mask

    def on(self, resource: str, day: date) -> int:
        return self._days.get((resource, day), 0)


@dataclass
class Request:
    """One learner's course and what they asked for. Planning updates the counters."""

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
    pickup: bool = False
    test_on: date | None = None
    # The last lesson, or the day they joined.
    waiting_since: date | None = None
    usual_instructor: str | None = None
    usual_vehicle: str | None = None
    usual_start: int | None = None
    lessons: list["Planned"] = field(default_factory=list)

    @property
    def habit(self) -> tuple[str | None, str | None, int | None]:
        """Instructor, vehicle and time to keep to: earlier lessons, else this run's first."""
        if self.usual_instructor is None and self.lessons:
            first = self.lessons[0]
            return first.instructor_id, first.vehicle_id, first.start
        return self.usual_instructor, self.usual_vehicle, self.usual_start


@dataclass(frozen=True, eq=False)
class Planned:
    learner_id: str
    enrollment_id: str
    instructor_id: str
    vehicle_id: str
    day: date
    start: int
    length: int
    pickup: bool

    @property
    def starts_at(self) -> datetime:
        return at(self.day, self.start)

    @property
    def ends_at(self) -> datetime:
        return self.starts_at + timedelta(minutes=self.length)


@dataclass(frozen=True)
class Stranded:
    """A booked lesson whose car or instructor is gone."""

    booking_id: str
    learner_id: str
    instructor_id: str
    vehicle_id: str
    interval: TimeInterval
    vehicle_class: str
    woman_only: bool
    pickup: bool


@dataclass(frozen=True)
class Unplaced:
    learner_id: str
    missing: int
    reason: str
    # The nearest free time outside what the learner asked for, for reception to offer.
    suggestion: Planned | None


@dataclass(frozen=True)
class Plan:
    lessons: list[Planned]
    unplaced: list[Unplaced]
    repaired: dict[str, Planned]
    unrepaired: list[str]


def at(day: date, start: int) -> datetime:
    return datetime(day.year, day.month, day.day, start // 60, start % 60, tzinfo=IST)


class Planner:
    def __init__(
        self,
        *,
        days: Sequence[date],
        instructors: Sequence[InstructorCandidate],
        vehicles: Sequence[VehicleCandidate],
        booked: Iterable[tuple[str, str, str, TimeInterval, bool]],
        blocked: Iterable[tuple[str, TimeInterval]],
        now: datetime,
        travel: int = 0,
        max_daily: int = 24,
        today: date | None = None,
    ) -> None:
        self.days = list(days)
        self.now = now
        self.travel = travel
        self.max_daily = max_daily
        self.today = today or now.astimezone(IST).date()
        horizon = max([*self.days, self.today])
        # Repairs may fall today or on a day the scheduler adds nothing to.
        self.calendar = [
            self.today + timedelta(days=n) for n in range((horizon - self.today).days + 1)
        ]
        self.instructors = list(instructors)
        self.shifts = {
            t.id: [(minutes(s.start), minutes(s.end)) for s in t.shifts] for t in instructors
        }
        self.cars: dict[str, list[VehicleCandidate]] = {}
        for vehicle in sorted(vehicles, key=lambda v: (len(v.label), v.label, v.id)):
            if vehicle.status == "available":
                self.cars.setdefault(vehicle.vehicle_class, []).append(vehicle)

        # `fixed` never changes while planning; `moving` holds what this run has placed.
        self.fixed = Busy()
        self.moving = Busy()
        self.load: Counter = Counter()
        self.placed: dict[tuple[str, date], list[Planned]] = {}
        self.demand: dict[str, dict[int, float]] = {}
        self.classes: set[str] = set()
        self.women_wanted = False
        self.budget = SEARCH_BUDGET
        for learner, instructor, vehicle, interval, pickup in booked:
            self._book(learner, instructor, vehicle, interval, pickup)
        for resource, interval in blocked:
            self.fixed.add(resource, interval, self.calendar)

    def _book(self, learner, instructor, vehicle, interval, pickup) -> None:
        before = self.travel if pickup else 0
        self.fixed.add(learner, interval, self.calendar)
        self.fixed.add(instructor, interval, self.calendar, before)
        self.fixed.add(vehicle, interval, self.calendar, before)
        self.load[instructor, interval.starts_at.astimezone(IST).date()] += 1

    # Placing and removing one planned lesson

    def _masks(self, start: int, length: int, pickup: bool) -> tuple[int, int]:
        """Units the learner is busy, and units the instructor and car are."""
        before = self.travel if pickup else 0
        return bits(start, start + length), bits(start - before, start + length)

    def _put(self, request: Request, lesson: Planned) -> None:
        own, staff = self._masks(lesson.start, lesson.length, lesson.pickup)
        self.moving.mark(lesson.learner_id, lesson.day, own)
        for resource in (lesson.instructor_id, lesson.vehicle_id):
            self.moving.mark(resource, lesson.day, staff)
            self.placed.setdefault((resource, lesson.day), []).append(lesson)
        self.load[lesson.instructor_id, lesson.day] += 1
        request.lessons.append(lesson)
        request.taken_days.add(lesson.day)
        request.week_counts[week_of(lesson.day)] += 1
        request.remaining -= 1

    def _take(self, request: Request, lesson: Planned) -> None:
        own, staff = self._masks(lesson.start, lesson.length, lesson.pickup)
        self.moving.clear(lesson.learner_id, lesson.day, own)
        for resource in (lesson.instructor_id, lesson.vehicle_id):
            self.moving.clear(resource, lesson.day, staff)
            self.placed[resource, lesson.day].remove(lesson)
        self.load[lesson.instructor_id, lesson.day] -= 1
        request.lessons.remove(lesson)
        request.taken_days.discard(lesson.day)
        request.week_counts[week_of(lesson.day)] -= 1
        request.remaining += 1

    # Searching

    def _teachers(self, request: Request) -> list[InstructorCandidate]:
        return [
            t
            for t in self.instructors
            if t.qualification in ("both", request.vehicle_class)
            and (not request.woman_only or t.gender == "female")
        ]

    def _on_shift(self, teacher: InstructorCandidate, day: date, start: int, length: int) -> bool:
        return day not in teacher.absent_dates and any(
            low <= start and start + length <= high for low, high in self.shifts[teacher.id]
        )

    def _starts(self, request: Request) -> range:
        first = -(-max(request.time_from, OPENS) // STEP) * STEP
        return range(first, min(request.time_to, CLOSES) - request.lesson_minutes + 1, STEP)

    def _open_days(self, request: Request) -> list[date]:
        return [
            day
            for day in self.days
            if day.weekday() in request.weekdays
            and day not in request.taken_days
            and request.week_counts[week_of(day)] < request.per_week
        ]

    def _teacher_cost(self, request: Request, teacher: InstructorCandidate, day: date) -> float:
        usual = request.habit[0]
        cost = LESSON_ALREADY_THAT_DAY * self.load[teacher.id, day]
        if teacher.id == usual:
            return cost
        if usual is not None:
            cost += NEW_INSTRUCTOR
        # Leave the people others cannot do without.
        if self.women_wanted and teacher.gender == "female" and not request.woman_only:
            cost += WOMAN_NOT_ASKED_FOR
        if teacher.qualification == "both" and self.classes - {request.vehicle_class}:
            cost += OTHER_CLASS_NEEDS_THEM
        return cost

    def _best(
        self,
        request: Request,
        days: Iterable[date],
        starts: Sequence[int],
        near: tuple[date, int] | None = None,
    ) -> Planned | None:
        """The cheapest free slot. `near` prefers one date and time, for repairs."""
        length = request.lesson_minutes
        _, usual_vehicle, usual_start = request.habit
        teachers = self._teachers(request)
        vehicles = sorted(
            self.cars.get(request.vehicle_class, ()), key=lambda v: v.id != usual_vehicle
        )
        crowd = self.demand.get(request.vehicle_class, {})
        best_cost, best = float("inf"), None
        for day in days:
            if near:
                day_cost = OTHER_DAY * abs((day - near[0]).days)
            else:
                close = any(abs((day - other).days) == 1 for other in request.taken_days)
                day_cost = NEXT_TO_ANOTHER_LESSON if close else 0
            if day_cost >= best_cost:
                continue
            ranked = sorted(
                (
                    (self._teacher_cost(request, t, day), t.name, t.id, t)
                    for t in teachers
                    if day not in t.absent_dates and self.load[t.id, day] < self.max_daily
                ),
                key=lambda item: item[:3],
            )
            if not ranked:
                continue
            taken = {
                r: self.fixed.on(r, day) | self.moving.on(r, day)
                for r in (request.learner_id, *(x[2] for x in ranked), *(v.id for v in vehicles))
            }
            for start in starts:
                if near:
                    cost = day_cost + abs(start - near[1]) / STEP
                elif usual_start is not None:
                    # Among equally close times, leave the busier one to others.
                    cost = day_cost + abs(start - usual_start) / STEP + crowd.get(start, 0)
                else:
                    cost = day_cost + BUSY_HOUR * crowd.get(start, 0)
                if cost + ranked[0][0] >= best_cost or at(day, start) <= self.now:
                    continue
                own, staff = self._masks(start, length, request.pickup)
                if taken[request.learner_id] & own:
                    continue
                vehicle = next((v for v in vehicles if not taken[v.id] & staff), None)
                if vehicle is None:
                    continue
                if usual_vehicle and vehicle.id != usual_vehicle:
                    cost += NEW_VEHICLE
                for teacher_cost, _, teacher_id, teacher in ranked:
                    if cost + teacher_cost >= best_cost:
                        break
                    if taken[teacher_id] & staff or not self._on_shift(
                        teacher, day, start, length
                    ):
                        continue
                    best_cost = cost + teacher_cost
                    best = Planned(
                        learner_id=request.learner_id,
                        enrollment_id=request.enrollment_id,
                        instructor_id=teacher_id,
                        vehicle_id=vehicle.id,
                        day=day,
                        start=start,
                        length=length,
                        pickup=request.pickup,
                    )
                    break
        return best

    def _find(self, request: Request) -> Planned | None:
        return self._best(request, self._open_days(request), self._starts(request))

    # Making room

    def _blocked_by_one(self, request: Request) -> Iterator[tuple[Planned, Planned]]:
        """(lesson that would fit, the one planned lesson in its way), without repeats."""
        seen: set[int] = set()
        length = request.lesson_minutes
        teachers = self._teachers(request)
        for day in self._open_days(request):
            for start in self._starts(request):
                own, staff = self._masks(start, length, request.pickup)
                if self.fixed.on(request.learner_id, day) & own or at(day, start) <= self.now:
                    continue

                def in_the_way(resource: str) -> list[Planned] | None:
                    """Planned lessons to move, or None when a real booking is there."""
                    if self.fixed.on(resource, day) & staff:  # noqa: B023
                        return None
                    return [
                        lesson
                        for lesson in self.placed.get((resource, day), ())  # noqa: B023
                        if self._masks(lesson.start, lesson.length, lesson.pickup)[1]
                        & staff  # noqa: B023
                    ]

                cars = [
                    (v.id, found)
                    for v in self.cars.get(request.vehicle_class, ())
                    if (found := in_the_way(v.id)) is not None and len(found) <= 1
                ]
                for teacher in teachers:
                    if not self._on_shift(teacher, day, start, length):
                        continue
                    found = in_the_way(teacher.id)
                    if found is None or len(found) > 1:
                        continue
                    if not found and self.load[teacher.id, day] >= self.max_daily:
                        continue
                    for car_id, other in cars:
                        blockers = {id(x): x for x in (*found, *other)}
                        if len(blockers) != 1:
                            continue
                        blocker = next(iter(blockers.values()))
                        if id(blocker) in seen or blocker.learner_id == request.learner_id:
                            continue
                        seen.add(id(blocker))
                        yield (
                            Planned(
                                learner_id=request.learner_id,
                                enrollment_id=request.enrollment_id,
                                instructor_id=teacher.id,
                                vehicle_id=car_id,
                                day=day,
                                start=start,
                                length=length,
                                pickup=request.pickup,
                            ),
                            blocker,
                        )

    def _make_room(self, request: Request, owners: dict[str, Request], depth: int = 0) -> bool:
        """Move one planned lesson, or a chain of two, so `request` gets a slot."""
        for lesson, blocker in list(self._blocked_by_one(request))[: MOVES_TRIED[depth]]:
            if self.budget <= 0:
                return False
            self.budget -= 1
            owner = owners.get(blocker.learner_id)
            if owner is None or blocker not in owner.lessons:
                continue
            self._take(owner, blocker)
            self._put(request, lesson)
            other = self._find(owner)
            if other:
                self._put(owner, other)
                return True
            if depth + 1 < len(MOVES_TRIED) and self._make_room(owner, owners, depth + 1):
                return True
            self._take(request, lesson)
            self._put(owner, blocker)
        return False

    # Repairing

    def _repair(
        self, stranded: Sequence[Stranded], flexible: dict[str, Request]
    ) -> tuple[dict[str, Planned], list[str]]:
        repaired: dict[str, Planned] = {}
        failed: list[Stranded] = []
        queue = sorted(stranded, key=lambda s: s.interval.starts_at)
        # The database still counts a stranded lesson's own car and instructor as taken.
        for lesson in queue:
            self._hold(lesson, self.moving.mark)
        for lesson in queue:
            self._hold(lesson, self.moving.clear)
            begins = lesson.interval.starts_at.astimezone(IST)
            day, start = begins.date(), begins.hour * 60 + begins.minute
            length = int((lesson.interval.ends_at - lesson.interval.starts_at).seconds / 60)
            request = Request(
                learner_id=lesson.learner_id,
                enrollment_id="",
                lesson_minutes=length,
                vehicle_class=lesson.vehicle_class,
                weekdays=frozenset(),
                time_from=start,
                time_to=start + length,
                per_week=0,
                woman_only=lesson.woman_only,
                remaining=0,
                taken_days=set(),
                week_counts=Counter(),
                pickup=lesson.pickup,
                usual_instructor=lesson.instructor_id,
                usual_vehicle=lesson.vehicle_id,
            )
            near = (day, start)
            new = self._best(request, [day], [start], near)
            wish = flexible.get(lesson.learner_id)
            if new is None and wish:
                # Only learners who let the school choose are given another time.
                request.time_from, request.time_to = wish.time_from, wish.time_to
                days = [
                    d
                    for d in self.calendar
                    if d == day or (d in self.days and d.weekday() in wish.weekdays
                                    and d not in wish.taken_days)
                ]
                new = self._best(request, days, self._starts(request), near)
            if new is None:
                self._hold(lesson, self.moving.mark)
                failed.append(lesson)
                continue
            repaired[lesson.booking_id] = new
            interval = TimeInterval(new.starts_at, new.ends_at)
            self._book(new.learner_id, new.instructor_id, new.vehicle_id, interval, new.pickup)
            if wish and new.day != day:
                wish.taken_days.add(new.day)
                wish.week_counts[week_of(day)] -= 1
                wish.week_counts[week_of(new.day)] += 1
        for lesson in failed:
            self._hold(lesson, self.moving.clear)
            self._book(
                lesson.learner_id, lesson.instructor_id, lesson.vehicle_id, lesson.interval, False
            )
        return repaired, [lesson.booking_id for lesson in failed]

    @staticmethod
    def _hold(lesson: Stranded, change) -> None:
        start = lesson.interval.starts_at.astimezone(IST)
        end = lesson.interval.ends_at.astimezone(IST)
        mask = bits(start.hour * 60 + start.minute, end.hour * 60 + end.minute)
        for resource in (lesson.learner_id, lesson.instructor_id, lesson.vehicle_id):
            change(resource, start.date(), mask)

    # The whole run

    def _options(self, request: Request, counts: dict[tuple, int]) -> int:
        """How many start times could work: few means hard to place."""
        days = tuple(self._open_days(request))
        starts = self._starts(request)
        length = request.lesson_minutes
        key = (days, starts, length, request.vehicle_class, request.woman_only)
        if key not in counts:
            teachers = self._teachers(request)
            counts[key] = sum(
                1
                for day in days
                for start in starts
                for t in teachers
                if self._on_shift(t, day, start, length)
                and not self.fixed.on(t.id, day) & bits(start, start + length)
            )
        return counts[key]

    def _wanted(self, request: Request) -> int:
        """How many lessons this run should add for the learner."""
        in_week = Counter(week_of(day) for day in self._open_days(request))
        room = sum(min(n, request.per_week - request.week_counts[w]) for w, n in in_week.items())
        return min(room, request.remaining)

    def _measure_demand(self, requests: Sequence[Request], wanted: dict[int, int]) -> None:
        """How contested each start time is, from 0 to 1, per vehicle class."""
        for request in requests:
            starts = self._starts(request)
            if not wanted[id(request)] or not len(starts):
                continue
            crowd = self.demand.setdefault(request.vehicle_class, {})
            for start in starts:
                crowd[start] = crowd.get(start, 0) + wanted[id(request)] / len(starts)
        for crowd in self.demand.values():
            peak = max(crowd.values())
            for start in crowd:
                crowd[start] /= peak

    def _why(self, request: Request) -> str:
        teachers = self._teachers(request)
        who = "woman instructor" if request.woman_only else "instructor"
        if not self.cars.get(request.vehicle_class):
            return f"No {request.vehicle_class} is available."
        if not teachers:
            return f"No {who} teaches {request.vehicle_class} lessons."
        if not any(
            self._on_shift(t, day, start, request.lesson_minutes)
            for t in teachers
            for day in self._open_days(request)
            for start in self._starts(request)
        ):
            return f"No {who} works at those times."
        return "Those times are full."

    def _suggest(self, request: Request) -> Planned | None:
        usual = request.habit
        wider = replace(
            request,
            weekdays=frozenset(range(7)),
            time_from=OPENS,
            time_to=CLOSES,
            per_week=7,
            usual_instructor=usual[0],
            usual_vehicle=usual[1],
            usual_start=usual[2] if usual[2] is not None else request.time_from,
        )
        return self._find(wider)

    def run(
        self, requests: Sequence[Request], stranded: Sequence[Stranded] = ()
    ) -> Plan:
        owners = {r.learner_id: r for r in requests}
        repaired, unrepaired = self._repair(stranded, owners)

        wanted = {id(r): self._wanted(r) for r in requests}
        self.classes = {r.vehicle_class for r in requests if wanted[id(r)]}
        self.women_wanted = any(r.woman_only for r in requests if wanted[id(r)])
        self._measure_demand(requests, wanted)
        # Fixed availability is shared by requests with the same constraints.
        option_counts: dict[tuple, int] = {}
        order = {
            id(r): (
                not (r.test_on and self.today <= r.test_on <= self.today + URGENT_TEST),
                -min((self.today - r.waiting_since).days // 7, 4) if r.waiting_since else 0,
                self._options(r, option_counts),
                position,
            )
            for position, r in enumerate(requests)
        }
        waiting = sorted((r for r in requests if wanted[id(r)]), key=lambda r: order[id(r)])
        while waiting:
            still = []
            for request in waiting:
                lesson = self._find(request)
                if lesson:
                    self._put(request, lesson)
                elif not self._make_room(request, owners):
                    continue
                if len(request.lessons) < wanted[id(request)]:
                    still.append(request)
            waiting = still

        unplaced = [
            Unplaced(r.learner_id, missing, self._why(r), self._suggest(r))
            for r in requests
            if (missing := wanted[id(r)] - len(r.lessons)) > 0
        ]
        lessons = sorted(
            (lesson for r in requests for lesson in r.lessons),
            key=lambda x: (x.day, x.start, x.learner_id),
        )
        return Plan(lessons, unplaced, repaired, unrepaired)
