"""The timetable algorithm on its own."""

import time as clock
from collections import Counter
from datetime import date, datetime, time, timedelta

from app.modules.scheduling.planner import Request, plan, week_of
from app.modules.scheduling.rules import (
    IST,
    InstructorCandidate,
    ShiftWindow,
    TimeInterval,
    VehicleCandidate,
)

MONDAY = date(2030, 1, 7)
WEEK = [MONDAY + timedelta(days=n) for n in range(6)]
NOW = datetime(2030, 1, 6, 18, tzinfo=IST)


def teacher(name: str, gender: str = "male", start="06:00", end="12:00", away=()):
    shifts = (ShiftWindow(start, end),)
    return InstructorCandidate(name, name, "both", shifts, gender, frozenset(away))


def car(number: int) -> VehicleCandidate:
    return VehicleCandidate(f"car{number}", f"Car {number}", "car")


def request(name: str, **changes) -> Request:
    fields = dict(
        learner_id=name,
        enrollment_id=name,
        lesson_minutes=45,
        vehicle_class="car",
        weekdays=frozenset(range(6)),
        time_from=6 * 60,
        time_to=20 * 60,
        per_week=3,
        woman_only=False,
        remaining=20,
        taken_days=set(),
        week_counts=Counter(),
    )
    return Request(**{**fields, **changes})


def run(requests, instructors=None, vehicles=None, booked=(), blocked=()):
    return plan(
        requests=requests,
        days=WEEK,
        instructors=instructors or [teacher("asha", "female")],
        vehicles=vehicles or [car(1)],
        booked=booked,
        blocked=blocked,
        now=NOW,
    )


def at(day: date, hour: int, mins: int = 0) -> TimeInterval:
    start = datetime.combine(day, time(hour, mins), IST)
    return TimeInterval(start, start + timedelta(minutes=45))


def test_lessons_are_spread_on_the_chosen_days_at_one_time():
    lessons, missing = run([request("a", weekdays=frozenset({0, 2, 4}), time_from=7 * 60)])
    assert not missing
    assert sorted(x.starts_at.weekday() for x in lessons) == [0, 2, 4]
    assert {x.starts_at.time() for x in lessons} == {time(7)}


def test_nobody_is_double_booked_and_everyone_gets_a_turn():
    # One car, one instructor, a two-hour window: only two lessons fit each day.
    requests = [request(n, time_from=7 * 60, time_to=9 * 60) for n in "abcde"]
    lessons, missing = run(requests)
    assert len(lessons) == 12
    spans = sorted((x.starts_at, x.ends_at) for x in lessons)
    assert all(first[1] <= second[0] for first, second in zip(spans, spans[1:], strict=False))
    counts = Counter(x.learner_id for x in lessons)
    assert max(counts.values()) - min(counts.values()) <= 1
    assert sum(m.missing for m in missing) == 3


def test_limits_bookings_shifts_and_absence_are_respected():
    instructors = [
        teacher("arun", start="06:00", end="08:00"),
        teacher("priya", "female", away=WEEK[:5]),
    ]
    lessons, missing = run(
        [request("a", woman_only=True), request("b", remaining=1, time_from=6 * 60)],
        instructors=instructors,
        booked=[("z", "arun", "car1", at(MONDAY, 6))],
    )
    by = {name: [x for x in lessons if x.learner_id == name] for name in "ab"}
    assert [x.starts_at.date() for x in by["a"]] == [WEEK[5]]
    assert len(by["b"]) == 1 and by["b"][0].instructor_id == "arun"
    assert [(m.learner_id, m.missing) for m in missing] == [("a", 2)]


def test_weekly_count_blocked_car_and_taken_day():
    full = request("a", week_counts=Counter({week_of(MONDAY): 3}))
    cancelled = request("b", weekdays=frozenset({0}), taken_days={MONDAY})
    blocked = request("c", weekdays=frozenset({1}))
    off_road = [("car1", TimeInterval(at(WEEK[1], 0).starts_at, at(WEEK[2], 0).starts_at))]
    lessons, missing = run([full, cancelled, blocked], blocked=off_road)
    assert lessons == []
    assert [(m.learner_id, m.missing) for m in missing] == [("c", 1)]


def test_a_busy_school_is_planned_quickly():
    teachers = [teacher(f"t{n}", start="06:00", end="20:00") for n in range(10)]
    started = clock.perf_counter()
    lessons, _ = run(
        [request(f"learner{n}") for n in range(200)],
        instructors=teachers,
        vehicles=[car(n) for n in range(12)],
    )
    elapsed = clock.perf_counter() - started
    assert len(lessons) == 600
    assert elapsed < 2, elapsed
