"""Transactional scheduling services for availability, locking, and trial holds (B03)."""

from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import Booking, Course, Entry, Instructor, Notice, Vehicle, now
from app.modules.scheduling.rules import (
    ACTIVE_BOOKING_STATUSES,
    IST,
    OPERATING_END,
    OPERATING_START,
    ExistingBooking,
    InstructorCandidate,
    ShiftWindow,
    TimeInterval,
    VehicleCandidate,
    generate_slots,
    has_resource_conflict,
    intervals_overlap,
    resource_is_eligible,
)
from app.security import get, require

EXCLUSION_SQLSTATE = "23P01"


def handle_exclusion_error(exc: IntegrityError) -> None:
    """Translate PostgreSQL exclusion violation (23P01) to 409 SLOT_UNAVAILABLE."""
    if getattr(exc.orig, "sqlstate", "") == EXCLUSION_SQLSTATE:
        raise AppError(409, "SLOT_UNAVAILABLE", "That slot was just taken.") from None
    raise exc


def parse_slot_id(slot_id: str) -> tuple[datetime, str, str]:
    """Parse `<unix_epoch>.<instructor_id>.<vehicle_id>` into (start_ist, inst, veh)."""
    try:
        stamp, instructor_id, vehicle_id = slot_id.split(".")
        start = datetime.fromtimestamp(int(stamp), tz=timezone.utc).astimezone(IST)
    except (ValueError, OverflowError, AttributeError, OSError):
        raise AppError(422, "INVALID_SLOT", "Select a current slot.") from None
    if not instructor_id or not vehicle_id:
        raise AppError(422, "INVALID_SLOT", "Select a current slot.")
    return start, instructor_id, vehicle_id


def lock_resources(
    db: Session,
    *,
    instructor_ids: Iterable[str] = (),
    vehicle_ids: Iterable[str] = (),
) -> tuple[dict[str, Instructor], dict[str, Vehicle]]:
    """Lock instructors then vehicles in sorted ID order to prevent deadlocks."""
    locked_instructors: dict[str, Instructor] = {}
    for inst_id in sorted(set(instructor_ids)):
        locked_instructors[inst_id] = get(db, Instructor, inst_id, lock=True)

    locked_vehicles: dict[str, Vehicle] = {}
    for veh_id in sorted(set(vehicle_ids)):
        locked_vehicles[veh_id] = get(db, Vehicle, veh_id, lock=True)

    return locked_instructors, locked_vehicles


def _load_absences_by_instructor(db: Session) -> dict[str, frozenset[date]]:
    rows = db.scalars(select(Entry).where(Entry.kind == "absence"))
    by_instructor: dict[str, set[date]] = {}
    for entry in rows:
        raw_date = entry.data.get("date")
        if entry.instructor_id and raw_date:
            by_instructor.setdefault(entry.instructor_id, set()).add(
                date.fromisoformat(str(raw_date))
            )
    return {inst_id: frozenset(dates) for inst_id, dates in by_instructor.items()}


def _load_vehicle_blocks(db: Session) -> list[tuple[str, TimeInterval]]:
    rows = db.scalars(select(Entry).where(Entry.kind == "vehicle_block"))
    blocks: list[tuple[str, TimeInterval]] = []
    for entry in rows:
        raw_start = entry.data.get("starts_at")
        raw_end = entry.data.get("ends_at")
        if entry.vehicle_id and raw_start and raw_end:
            blocks.append(
                (
                    entry.vehicle_id,
                    TimeInterval(
                        starts_at=datetime.fromisoformat(str(raw_start)),
                        ends_at=datetime.fromisoformat(str(raw_end)),
                    ),
                )
            )
    return blocks


def _to_instructor_candidate(
    row: Instructor, absent_dates: frozenset[date] = frozenset()
) -> InstructorCandidate:
    shifts = tuple(
        ShiftWindow(start=str(pair[0]), end=str(pair[1])) for pair in (row.shifts or ())
    )
    return InstructorCandidate(
        id=row.id,
        name=row.name,
        qualification=row.qualification,
        shifts=shifts,
        gender=row.gender,
        absent_dates=absent_dates,
    )


def _to_vehicle_candidate(row: Vehicle) -> VehicleCandidate:
    return VehicleCandidate(
        id=row.id,
        label=row.label,
        vehicle_class=row.vehicle_class,
        status=row.status,
    )


def _to_existing_booking(row: Booking) -> ExistingBooking:
    return ExistingBooking(
        interval=TimeInterval(starts_at=row.starts_at, ends_at=row.ends_at),
        learner_id=row.learner_id,
        instructor_id=row.instructor_id,
        vehicle_id=row.vehicle_id,
        status=row.status,
    )


def search_availability(
    db: Session,
    *,
    learner_id: str,
    course: Course,
    day: date,
    earliest: time = OPERATING_START,
    latest: time = OPERATING_END,
    gender_preference: str | None = None,
    ignore_booking_id: str | None = None,
    clock_now: datetime | None = None,
    limit: int = 60,
) -> list[dict[str, object]]:
    """Search bookable IST slots including B02 vehicle blocks and absences.

    Does not create any hold or mutate database state.
    """
    absences = _load_absences_by_instructor(db)
    instructors = [
        _to_instructor_candidate(row, absences.get(row.id, frozenset()))
        for row in db.scalars(select(Instructor).order_by(Instructor.name))
    ]
    vehicles = [
        _to_vehicle_candidate(row)
        for row in db.scalars(select(Vehicle).order_by(Vehicle.label))
    ]
    blocked_intervals = _load_vehicle_blocks(db)

    all_bookings = db.scalars(select(Booking))
    existing = [
        _to_existing_booking(row)
        for row in all_bookings
        if row.status in ACTIVE_BOOKING_STATUSES and row.id != ignore_booking_id
    ]

    slots = generate_slots(
        day=day,
        lesson_minutes=course.lesson_minutes,
        vehicle_class=course.vehicle_class,
        learner_id=learner_id,
        instructors=instructors,
        vehicles=vehicles,
        existing_bookings=existing,
        now=clock_now if clock_now is not None else now(),
        earliest=earliest,
        latest=latest,
        gender_preference=gender_preference,
        limit=limit,
        blocked_intervals=blocked_intervals,
    )
    return [
        {
            "slot_id": slot.slot_id,
            "starts_at": slot.starts_at,
            "ends_at": slot.ends_at,
            "instructor_name": slot.instructor_name,
            "vehicle_label": slot.vehicle_label,
        }
        for slot in slots
    ]


def has_active_conflict(
    db: Session,
    *,
    starts_at: datetime,
    ends_at: datetime,
    learner_id: str,
    instructor_id: str,
    vehicle_id: str,
    ignore_booking_id: str | None = None,
) -> bool:
    """Check active overlaps separately for learner, instructor, and vehicle."""
    candidate = TimeInterval(starts_at=starts_at, ends_at=ends_at)
    existing = [
        _to_existing_booking(row)
        for row in db.scalars(select(Booking))
        if row.status in ACTIVE_BOOKING_STATUSES and row.id != ignore_booking_id
    ]
    return has_resource_conflict(
        candidate,
        existing,
        learner_id=learner_id,
        instructor_id=instructor_id,
        vehicle_id=vehicle_id,
    )


def _validate_and_assign_slot(
    db: Session,
    *,
    learner_id: str,
    course: Course,
    slot_id: str,
    ignore_booking_id: str | None = None,
    clock_now: datetime | None = None,
) -> tuple[datetime, datetime, Instructor, Vehicle]:
    start, instructor_id, vehicle_id = parse_slot_id(slot_id)
    instructors, vehicles = lock_resources(
        db,
        instructor_ids=(instructor_id,),
        vehicle_ids=(vehicle_id,),
    )
    instructor = instructors[instructor_id]
    vehicle = vehicles[vehicle_id]
    end = start + timedelta(minutes=course.lesson_minutes)
    current = clock_now if clock_now is not None else now()
    require(start > current, 409, "SLOT_UNAVAILABLE", "That slot is in the past.")

    absences = _load_absences_by_instructor(db).get(instructor.id, frozenset())
    require(
        resource_is_eligible(
            _to_instructor_candidate(instructor, absences),
            _to_vehicle_candidate(vehicle),
            course.vehicle_class,
            start,
            end,
        ),
        409,
        "SLOT_UNAVAILABLE",
        "That slot is unavailable.",
    )

    candidate = TimeInterval(starts_at=start, ends_at=end)
    vehicle_blocked = any(
        res_id == vehicle.id and intervals_overlap(candidate, block)
        for res_id, block in _load_vehicle_blocks(db)
    )
    require(not vehicle_blocked, 409, "SLOT_UNAVAILABLE", "That vehicle is blocked.")

    conflict = has_active_conflict(
        db,
        starts_at=start,
        ends_at=end,
        learner_id=learner_id,
        instructor_id=instructor.id,
        vehicle_id=vehicle.id,
        ignore_booking_id=ignore_booking_id,
    )
    require(not conflict, 409, "SLOT_UNAVAILABLE", "That slot was just taken.")
    return start, end, instructor, vehicle


def reserve_trial(
    db: Session,
    *,
    learner_id: str,
    course: Course,
    slot_id: str,
    pickup_requested: bool = False,
    clock_now: datetime | None = None,
) -> Booking:
    """Reserve a trial slot inside the caller's transaction.

    Public cross-module entry point for D04 enquiry trial / conversion flows.
    Flushes and translates exclusion violations (23P01), never commits.
    """
    start, end, instructor, vehicle = _validate_and_assign_slot(
        db,
        learner_id=learner_id,
        course=course,
        slot_id=slot_id,
        clock_now=clock_now,
    )
    booking = Booking(
        learner_id=learner_id,
        enrollment_id=None,
        instructor_id=instructor.id,
        vehicle_id=vehicle.id,
        starts_at=start,
        ends_at=end,
        kind="trial",
        status="scheduled",
        version=1,
        pickup_requested=pickup_requested,
    )
    try:
        db.add(booking)
        db.flush()
    except IntegrityError as exc:
        handle_exclusion_error(exc)

    db.add(
        Notice(
            learner_id=learner_id,
            dedupe=f"{booking.id}:{booking.version}:{booking.status}",
            message=(
                "Your trial lesson is booked for "
                + start.astimezone(IST).strftime("%d %b at %H:%M IST")
            ),
        )
    )
    db.flush()
    return booking
