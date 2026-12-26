from datetime import date, datetime, time, timezone

import pytest

from app.modules.scheduling.rules import (
    IST,
    ExistingBooking,
    InstructorCandidate,
    ShiftWindow,
    TimeInterval,
    VehicleCandidate,
    can_learner_reschedule,
    cancellation_credit_cost,
    generate_slots,
    has_resource_conflict,
    intervals_overlap,
    is_within_operating_hours,
    resource_is_eligible,
    shift_covers,
    validate_duration,
)

DAY = date(2027, 1, 4)


def ist(hour: int, minute: int = 0, *, d: date = DAY) -> datetime:
    return datetime.combine(d, time(hour, minute), tzinfo=IST)


def make_instructor(
    instructor_id: str = "inst-1",
    *,
    name: str = "Rohan",
    qualification: str = "car",
    shifts: tuple[ShiftWindow, ...] = (ShiftWindow("06:00", "14:00"),),
    gender: str | None = "male",
    absent_dates: frozenset[date] = frozenset(),
) -> InstructorCandidate:
    return InstructorCandidate(
        id=instructor_id,
        name=name,
        qualification=qualification,
        shifts=shifts,
        gender=gender,
        absent_dates=absent_dates,
    )


def make_vehicle(
    vehicle_id: str = "veh-1",
    *,
    label: str = "Car 1",
    vehicle_class: str = "car",
    status: str = "available",
) -> VehicleCandidate:
    return VehicleCandidate(
        id=vehicle_id,
        label=label,
        vehicle_class=vehicle_class,
        status=status,
    )


def test_validate_duration_accepts_expected_and_rejects_mismatch() -> None:
    assert validate_duration(ist(7, 0), ist(7, 45), expected_minutes=45) == 45

    with pytest.raises(ValueError, match="Expected duration"):
        validate_duration(ist(7, 0), ist(7, 30), expected_minutes=45)

    with pytest.raises(ValueError, match="timezone-aware"):
        validate_duration(datetime(2027, 1, 4, 7, 0), datetime(2027, 1, 4, 7, 45))

    with pytest.raises(ValueError, match="strictly after"):
        validate_duration(ist(8, 0), ist(8, 0))


def test_operating_hours_enforced_in_ist_even_for_utc_inputs() -> None:
    # 06:00 IST == 00:30 UTC, 20:00 IST == 14:30 UTC
    assert is_within_operating_hours(
        datetime(2027, 1, 4, 0, 30, tzinfo=timezone.utc),
        datetime(2027, 1, 4, 1, 15, tzinfo=timezone.utc),
    )
    assert is_within_operating_hours(ist(19, 15), ist(20, 0))
    assert not is_within_operating_hours(ist(5, 45), ist(6, 30))
    assert not is_within_operating_hours(ist(19, 30), ist(20, 15))
    assert not is_within_operating_hours(ist(23, 30), ist(0, 30, d=date(2027, 1, 5)))


def test_adjacent_lessons_pass_and_overlapping_lessons_fail() -> None:
    first = TimeInterval(ist(7, 0), ist(7, 45))
    adjacent = TimeInterval(ist(7, 45), ist(8, 30))
    partial = TimeInterval(ist(7, 30), ist(8, 15))
    contained = TimeInterval(ist(7, 10), ist(7, 40))

    assert not intervals_overlap(first, adjacent)
    assert intervals_overlap(first, partial)
    assert intervals_overlap(first, contained)


def test_resource_conflicts_checked_separately_and_ignore_cancelled() -> None:
    existing = [
        ExistingBooking(
            interval=TimeInterval(ist(7, 0), ist(7, 45)),
            learner_id="learner-1",
            instructor_id="inst-1",
            vehicle_id="veh-1",
            status="scheduled",
        ),
        ExistingBooking(
            interval=TimeInterval(ist(8, 0), ist(8, 45)),
            learner_id="learner-2",
            instructor_id="inst-2",
            vehicle_id="veh-2",
            status="cancelled",
        ),
    ]
    overlap = TimeInterval(ist(7, 30), ist(8, 15))
    adjacent = TimeInterval(ist(7, 45), ist(8, 30))

    assert has_resource_conflict(overlap, existing, learner_id="learner-1")
    assert has_resource_conflict(overlap, existing, instructor_id="inst-1")
    assert has_resource_conflict(overlap, existing, vehicle_id="veh-1")
    assert not has_resource_conflict(
        overlap,
        existing,
        learner_id="learner-9",
        instructor_id="inst-9",
        vehicle_id="veh-9",
    )
    assert not has_resource_conflict(
        adjacent,
        existing,
        learner_id="learner-1",
        instructor_id="inst-1",
        vehicle_id="veh-1",
    )
    assert not has_resource_conflict(
        TimeInterval(ist(8, 0), ist(8, 45)),
        existing,
        learner_id="learner-2",
        instructor_id="inst-2",
        vehicle_id="veh-2",
    )


def test_cancellation_threshold_exact_180_minutes_and_staff_disruption() -> None:
    lesson_start = ist(10, 0)

    # Exactly 180 minutes before -> free (0 credits)
    assert cancellation_credit_cost(lesson_start, at=ist(7, 0)) == 0
    assert can_learner_reschedule(lesson_start, at=ist(7, 0)) is True

    # 179 minutes before -> late cancellation (1 credit)
    assert cancellation_credit_cost(lesson_start, at=ist(7, 1)) == 1
    assert can_learner_reschedule(lesson_start, at=ist(7, 1)) is False

    # Staff disruption or needs_reassignment never costs a credit
    assert (
        cancellation_credit_cost(lesson_start, at=ist(9, 30), staff_disruption=True)
        == 0
    )
    assert (
        cancellation_credit_cost(
            lesson_start, at=ist(9, 30), status="needs_reassignment"
        )
        == 0
    )
    assert (
        can_learner_reschedule(lesson_start, at=ist(9, 30), status="needs_reassignment")
        is True
    )

    # Trials / non-lessons never consume lesson credits
    assert cancellation_credit_cost(lesson_start, at=ist(9, 45), kind="trial") == 0


def test_shift_and_resource_eligibility() -> None:
    inst = make_instructor(
        qualification="both",
        shifts=(ShiftWindow("07:00", "11:00"),),
        absent_dates=frozenset({date(2027, 1, 5)}),
    )
    car = make_vehicle(vehicle_class="car")
    garage_car = make_vehicle("veh-2", status="garage")
    scooter = make_vehicle("veh-3", vehicle_class="two_wheeler")

    assert shift_covers(inst.shifts, ist(7, 0), ist(7, 45))
    assert not shift_covers(inst.shifts, ist(6, 45), ist(7, 30))
    assert resource_is_eligible(inst, car, "car", ist(7, 0), ist(7, 45))
    assert not resource_is_eligible(inst, garage_car, "car", ist(7, 0), ist(7, 45))
    assert not resource_is_eligible(inst, scooter, "car", ist(7, 0), ist(7, 45))
    assert not resource_is_eligible(
        inst,
        car,
        "car",
        ist(7, 0, d=date(2027, 1, 5)),
        ist(7, 45, d=date(2027, 1, 5)),
    )


def test_generate_slots_filters_conflicts_blocks_past_and_gender() -> None:
    male = make_instructor("inst-m", name="Arjun", gender="male")
    female = make_instructor("inst-f", name="Meera", gender="female")
    car = make_vehicle("veh-1", label="Car 7")
    existing = [
        ExistingBooking(
            interval=TimeInterval(ist(7, 0), ist(7, 45)),
            learner_id="learner-other",
            instructor_id="inst-f",
            vehicle_id="veh-1",
            status="scheduled",
        )
    ]
    blocks = [("veh-1", TimeInterval(ist(8, 0), ist(9, 0)))]

    slots = generate_slots(
        day=DAY,
        lesson_minutes=45,
        vehicle_class="car",
        learner_id="learner-1",
        instructors=[male, female],
        vehicles=[car],
        existing_bookings=existing,
        now=ist(6, 30),
        earliest=time(6, 0),
        latest=time(10, 0),
        gender_preference="female",
        blocked_intervals=blocks,
    )

    # 06:00-06:30 skipped (<= now); 06:45 overlaps 07:00-07:45 booking;
    # 07:00-07:30 overlap booking; 07:45-08:45 overlap 08:00-09:00 block;
    # first valid slot is 09:00-09:45, then 09:15-10:00.
    starts = [(s.starts_at, s.ends_at) for s in slots]
    assert starts == [(ist(9, 0), ist(9, 45)), (ist(9, 15), ist(10, 0))]
    assert all(s.instructor_id == "inst-f" and s.vehicle_id == "veh-1" for s in slots)
    assert slots[0].slot_id == f"{int(ist(9, 0).astimezone(timezone.utc).timestamp())}.inst-f.veh-1"
