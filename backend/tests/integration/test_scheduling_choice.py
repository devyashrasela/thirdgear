"""Who gets assigned to a lesson, and who covers when they are away."""

from datetime import date, datetime, time, timedelta

from app.modules.scheduling.rules import (
    IST,
    ExistingBooking,
    InstructorCandidate,
    ShiftWindow,
    TimeInterval,
    VehicleCandidate,
    generate_slots,
)

DAY = date(2030, 1, 7)
NOW = datetime(2030, 1, 1, tzinfo=IST)
SHIFT = (ShiftWindow("06:00", "12:00"),)


def teacher(identifier: str) -> InstructorCandidate:
    return InstructorCandidate(identifier, identifier.title(), "both", SHIFT)


def car(identifier: str) -> VehicleCandidate:
    return VehicleCandidate(identifier, identifier, "car")


def booked(hour: int, instructor: str, vehicle: str) -> ExistingBooking:
    start = datetime.combine(DAY, time(hour), tzinfo=IST)
    span = TimeInterval(start, start + timedelta(minutes=45))
    return ExistingBooking(span, "someone", instructor, vehicle)


def first_slot(**extra):
    return generate_slots(
        day=DAY,
        lesson_minutes=45,
        vehicle_class="car",
        learner_id="me",
        instructors=[teacher("asha"), teacher("bina")],
        vehicles=[car("car1"), car("car2")],
        now=NOW,
        **extra,
    )[0]


def test_work_goes_to_whoever_has_less_of_it_that_day():
    slot = first_slot(existing_bookings=[booked(9, "asha", "car1")])
    assert (slot.instructor_id, slot.vehicle_id) == ("bina", "car2")
    assert not slot.usual_instructor


def test_a_learner_keeps_their_usual_instructor_and_car():
    slot = first_slot(
        existing_bookings=[booked(9, "bina", "car2")],
        preferred_instructor_id="bina",
        preferred_vehicle_id="car2",
    )
    assert (slot.instructor_id, slot.vehicle_id) == ("bina", "car2")
    assert slot.usual_instructor


def test_the_usual_instructor_gives_way_when_busy():
    slot = first_slot(
        existing_bookings=[booked(6, "bina", "car2")],
        preferred_instructor_id="bina",
    )
    assert slot.instructor_id == "asha"
