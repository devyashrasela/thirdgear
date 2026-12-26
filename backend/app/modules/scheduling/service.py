"""Transactional scheduling services for availability, locking, and trial holds (B03)."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models import (
    Action,
    Booking,
    Course,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Notice,
    Vehicle,
    now,
)
from app.modules.finance.gst import included_gst
from app.modules.fleet.papers import all_papers, due_dates
from app.modules.licences import cases as licence_cases
from app.modules.notifications.staff import booking_changed
from app.modules.scheduling import grace
from app.modules.scheduling.preferences import wants_woman
from app.modules.scheduling.rules import (
    ACTIVE_BOOKING_STATUSES,
    IST,
    OCCUPYING_BOOKING_STATUSES,
    OPERATING_END,
    OPERATING_START,
    ExistingBooking,
    InstructorCandidate,
    ShiftWindow,
    TimeInterval,
    VehicleCandidate,
    can_learner_reschedule,
    cancellation_credit_cost,
    extra_lesson_price,
    generate_slots,
    has_resource_conflict,
    intervals_overlap,
    rank_instructors,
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


def lock_vehicle_class(db: Session, vehicle_class: str) -> None:
    """Lock every car of a class in ID order, before any one of them is changed.

    Two breakdowns at once would otherwise each hold one car and wait for the other.
    """
    ids = [v.id for v in db.scalars(select(Vehicle).where(Vehicle.vehicle_class == vehicle_class))]
    lock_resources(db, vehicle_ids=ids)


def instructor_away(db: Session, row: Booking) -> bool:
    absent = _load_absences_by_instructor(db).get(row.instructor_id, frozenset())
    return row.starts_at.astimezone(IST).date() in absent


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
        if entry.vehicle_id and raw_start and raw_end and not entry.data.get("cancelled_at"):
            blocks.append(
                (
                    entry.vehicle_id,
                    TimeInterval(
                        starts_at=datetime.fromisoformat(str(raw_start)),
                        ends_at=datetime.fromisoformat(str(raw_end)),
                    ),
                )
            )
    return blocks + _lapsed_intervals(db, today=now().astimezone(IST).date())


def _lapsed_intervals(db: Session, *, today: date) -> list[tuple[str, TimeInterval]]:
    """Times each vehicle cannot be booked because of its dates.

    Legal papers block every lesson after their last valid day. A service date
    blocks the car only once it is actually overdue.
    """
    papers = all_papers(db)
    forever = datetime(9000, 1, 1, tzinfo=IST)
    blocks = []
    for car in db.scalars(select(Vehicle)):
        for what, due in due_dates(car, papers.get(car.id, {})):
            if what == "Service":
                if due >= today:
                    continue
            start = datetime.combine(due + timedelta(days=1), datetime.min.time(), IST)
            blocks.append((car.id, TimeInterval(starts_at=start, ends_at=forever)))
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


def _usual_booking(bookings: Iterable[Booking], learner_id: str) -> Booking | None:
    """The learner's latest taken or booked lesson: who and what they know."""
    mine = [
        row
        for row in bookings
        if row.learner_id == learner_id
        and row.status in (*ACTIVE_BOOKING_STATUSES, "complete")
    ]
    return max(mine, key=lambda row: row.starts_at, default=None)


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
    practice_car_id: str | None = None,
    instructor_id: str | None = None,
) -> list[dict[str, object]]:
    """Search bookable IST slots including B02 vehicle blocks and absences.

    Does not create any hold or mutate database state.
    """
    absences = _load_absences_by_instructor(db)
    instructors = [
        _to_instructor_candidate(row, absences.get(row.id, frozenset()))
        for row in db.scalars(select(Instructor).order_by(Instructor.name))
        if instructor_id in (None, row.id)
    ]
    vehicles = [
        _to_vehicle_candidate(row)
        for row in db.scalars(select(Vehicle).order_by(Vehicle.label))
    ]
    blocked_intervals = _load_vehicle_blocks(db)

    all_bookings = list(db.scalars(select(Booking)))
    usual = _usual_booking(all_bookings, learner_id)
    existing = [
        _to_existing_booking(row)
        for row in all_bookings
        if row.status in OCCUPYING_BOOKING_STATUSES and row.id != ignore_booking_id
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
        preferred_instructor_id=usual.instructor_id if usual else None,
        preferred_vehicle_id=practice_car_id or (usual.vehicle_id if usual else None),
        required_vehicle_id=practice_car_id,
    )
    return [
        {
            "slot_id": slot.slot_id,
            "starts_at": slot.starts_at,
            "ends_at": slot.ends_at,
            "instructor_name": slot.instructor_name,
            "vehicle_label": slot.vehicle_label,
            "usual_instructor": slot.usual_instructor,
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
        if row.status in OCCUPYING_BOOKING_STATUSES and row.id != ignore_booking_id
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
    booking_changed(db, booking, _diary(db, booking, "New trial lesson"))
    db.flush()
    return booking


def _diary(db: Session, row: Booking, what: str) -> str:
    """One line for staff about a booking."""
    return (
        f"{what}: {row.starts_at.astimezone(IST):%d %b at %H:%M} IST with "
        f"{get(db, Instructor, row.instructor_id).name} in {get(db, Vehicle, row.vehicle_id).label}."
    )


def credit_summary(
    db: Session, enrollment: Enrollment, bookings: list[Booking] | None = None
) -> dict[str, int]:
    """Return reserved, consumed, and remaining lesson credits for an enrollment.

    Public cross-module helper for D04 (/me/enrollments).
    """
    if bookings is None:
        bookings = db.scalars(select(Booking).where(Booking.enrollment_id == enrollment.id))
    rows = [b for b in bookings if b.enrollment_id == enrollment.id and b.kind == "lesson"]
    reserved = sum(1 for b in rows if b.status in ACTIVE_BOOKING_STATUSES)
    consumed = sum(1 for b in rows if b.status in ("complete", "late_cancelled"))
    return {
        "total": enrollment.credits,
        "reserved": reserved,
        "consumed": consumed,
        "remaining_unreserved": enrollment.credits - reserved - consumed,
    }


def _describe_booking(db: Session, row: Booking, *, clock_now: datetime | None = None) -> dict[str, object]:
    from app.models import public

    current = clock_now if clock_now is not None else now()
    return {
        **public(row),
        "vehicle_label": get(db, Vehicle, row.vehicle_id).label,
        "learner_name": get(db, Learner, row.learner_id).name,
        "instructor_name": get(db, Instructor, row.instructor_id).name,
        "credit_cost": grace.credit_cost(db, row, at=current),
    }


def _queue_notice(db: Session, row: Booking, message: str) -> None:
    db.add(
        Notice(
            learner_id=row.learner_id,
            dedupe=f"{row.id}:{row.version}:{row.status}",
            message=message,
        )
    )


def run_idempotent(
    db: Session,
    *,
    actor_id: str,
    key: str,
    payload: object,
    work,
) -> dict[str, object]:
    """Execute a write once per (actor_id, key) inside a single transaction."""
    require(key and len(key) <= 150, 422, "ACTION_KEY_REQUIRED", "Supply an Idempotency-Key.")
    scope = f"{actor_id}:{key}"
    digest = hashlib.sha256(
        json.dumps(jsonable_encoder(payload), sort_keys=True).encode()
    ).hexdigest()

    bind = getattr(db, "bind", None)
    if bind is not None and getattr(bind.dialect, "name", None) == "postgresql":
        db.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:scope,0))"),
            {"scope": scope},
        )

    previous = db.scalar(select(Action).where(Action.scope == scope))
    if previous is not None:
        require(
            previous.digest == digest,
            409,
            "KEY_REUSED",
            "Action key already used for a different request.",
        )
        return previous.result

    try:
        result = jsonable_encoder(work())
        db.add(Action(scope=scope, digest=digest, result=result))
        db.commit()
        return result
    except IntegrityError as exc:
        if hasattr(db, "rollback"):
            db.rollback()
        handle_exclusion_error(exc)
    except Exception:
        if hasattr(db, "rollback"):
            db.rollback()
        raise


def course_prices(db: Session) -> list[Entry]:
    return list(db.scalars(select(Entry).where(Entry.kind == "course_price")))


def extra_lesson_paise(db: Session, course: Course, prices: list[Entry] | None = None) -> int:
    """Price of one lesson beyond the course entitlement.

    Pass `course_prices` when pricing several courses, to read them once.
    """
    own = [
        entry
        for entry in (course_prices(db) if prices is None else prices)
        if entry.data.get("course_id") == course.id
    ]
    if own:
        latest = max(own, key=lambda entry: (entry.created_at, entry.id))
        if latest.data.get("extra_lesson_paise"):
            return latest.data["extra_lesson_paise"]
    return extra_lesson_price(course_fee_paise=course.fee_paise, course_lessons=course.lessons)


def set_extra_lesson_paise(db: Session, course: Course, paise: int | None, *, author: str) -> None:
    """Each change is a new row, so charges already raised keep their price."""
    data = {"course_id": course.id, "extra_lesson_paise": paise}
    db.add(Entry(kind="course_price", author=author, data=data))
    db.flush()


def create_booking_tx(
    db: Session,
    *,
    user,
    gst_rate_percent: int = 18,
    enrollment_id: str,
    slot_id: str,
    pickup_requested: bool = False,
    accept_extra_paise: int = 0,
    clock_now: datetime | None = None,
) -> dict[str, object]:
    """Create a lesson booking after locking enrollment and resources."""
    enrollment = get(db, Enrollment, enrollment_id, lock=True)
    require(
        user.role in ("owner", "receptionist")
        or (user.role == "learner" and user.learner_id == enrollment.learner_id)
    )
    summary = credit_summary(db, enrollment)
    used_up = summary["remaining_unreserved"] <= 0
    # Accepting the fee books a class outside the package, even with credits left.
    extra = used_up or accept_extra_paise > 0
    course = get(db, Course, enrollment.course_id)
    price = extra_lesson_paise(db, course)
    if extra:
        require(
            accept_extra_paise == price,
            409,
            "NO_CREDITS" if used_up else "CONFIRMATION_CHANGED",
            f"An extra lesson costs ₹{price // 100}. Confirm the fee to book it.",
        )
    start, end, instructor, vehicle = _validate_and_assign_slot(
        db,
        learner_id=enrollment.learner_id,
        course=course,
        slot_id=slot_id,
        clock_now=clock_now,
    )
    row = Booking(
        enrollment_id=enrollment.id,
        learner_id=enrollment.learner_id,
        instructor_id=instructor.id,
        vehicle_id=vehicle.id,
        starts_at=start,
        ends_at=end,
        kind="extra" if extra else "lesson",
        status="scheduled",
        version=1,
        pickup_requested=pickup_requested,
    )
    db.add(row)
    db.flush()
    if extra:
        get(db, Learner, enrollment.learner_id, lock=True)
        _, cgst, sgst = included_gst(price, gst_rate_percent)
        db.add(
            Entry(
                kind="charge",
                learner_id=enrollment.learner_id,
                author=user.id,
                data={
                    "amount_paise": price,
                    "government_paise": 0,
                    "gst_paise": cgst + sgst,
                    "gst_rate_percent": gst_rate_percent,
                    "description": "Extra lesson on " + start.astimezone(IST).strftime("%d %b %H:%M"),
                    "course_id": course.id,
                    "enrollment_id": enrollment.id,
                    "booking_id": row.id,
                },
            )
        )
    _queue_notice(
        db,
        row,
        "Your driving lesson is booked for "
        + start.astimezone(IST).strftime("%d %b at %H:%M IST")
        + f" with {instructor.name} in {vehicle.label}.",
    )
    booking_changed(db, row, _diary(db, row, "New lesson"), by=user)
    updated_summary = credit_summary(db, enrollment)
    return {
        **_describe_booking(db, row, clock_now=clock_now),
        "remaining_unreserved": updated_summary["remaining_unreserved"],
    }


def cancel_booking_tx(
    db: Session,
    *,
    user,
    booking_id: str,
    expected_version: int,
    accepted_credit_cost: int,
    clock_now: datetime | None = None,
) -> dict[str, object]:
    """Cancel a booking using exact 180-minute credit rules and version check."""
    row = get(db, Booking, booking_id, lock=True)
    require(
        row.status in ACTIVE_BOOKING_STATUSES,
        409,
        "STALE_VERSION",
        "This booking has already changed.",
    )
    require(
        user.role in ("owner", "receptionist")
        or (user.role == "learner" and user.learner_id == row.learner_id)
    )
    require(row.version == expected_version, 409, "STALE_VERSION", "Refresh the booking.")
    require(
        row.kind != "test" or user.role in ("owner", "receptionist"),
        403,
        "FORBIDDEN",
        "Ask reception to change your driving test.",
    )

    current = clock_now if clock_now is not None else now()
    cost = grace.credit_cost(db, row, at=current)
    require(
        accepted_credit_cost == cost,
        409,
        "CONFIRMATION_CHANGED",
        "Confirm the current cancellation cost.",
    )
    late_extra = row.kind == "extra" and cancellation_credit_cost(
        row.starts_at, at=current, kind="lesson", status=row.status
    )
    if row.kind == "extra" and not late_extra:
        _void_extra_charge(db, row)
    if row.kind == "test":
        _release_test_attempt(db, row)
    row.status = "late_cancelled" if cost or late_extra else "cancelled"
    row.version += 1
    db.flush()
    _queue_notice(
        db,
        row,
        f"Your lesson on {row.starts_at.astimezone(IST):%d %b at %H:%M} IST is cancelled."
        + (" It was inside 3 hours, so it still counts." if row.status == "late_cancelled" else ""),
    )
    booking_changed(db, row, _diary(db, row, "Cancelled"), by=user)
    return _describe_booking(db, row, clock_now=current)


def move_booking_tx(
    db: Session,
    *,
    user,
    booking_id: str,
    expected_version: int,
    slot_id: str,
    action: str,
    clock_now: datetime | None = None,
) -> dict[str, object]:
    """Reschedule or reassign atomically; preserves the original row on any failure."""
    row = get(db, Booking, booking_id, lock=True)
    require(
        row.status in ACTIVE_BOOKING_STATUSES,
        409,
        "STALE_VERSION",
        "This booking has already changed.",
    )
    if action == "reassign":
        require(user.role in ("owner", "receptionist"))
    else:
        require(
            user.role in ("owner", "receptionist")
            or (user.role == "learner" and user.learner_id == row.learner_id)
        )
    require(row.version == expected_version, 409, "STALE_VERSION", "Refresh the booking.")

    require(
        row.kind != "test" or user.role in ("owner", "receptionist"),
        403,
        "FORBIDDEN",
        "Ask reception to change your driving test.",
    )
    current = clock_now if clock_now is not None else now()
    if row.kind == "test":
        licence_cases.lock_licence(db, row.learner_id)
    if (
        user.role == "learner"
        and not can_learner_reschedule(row.starts_at, at=current, status=row.status)
        and grace.credit_cost(db, row, at=current)
    ):
        raise AppError(409, "LATE_MOVE", "Contact reception for a late change.")

    course = course_for_booking(db, row)

    # Validate replacement BEFORE mutating row so failed moves keep original intact.
    new_start, new_end, new_inst, new_veh = _validate_and_assign_slot(
        db,
        learner_id=row.learner_id,
        course=course,
        slot_id=slot_id,
        ignore_booking_id=row.id,
        clock_now=current,
    )
    what, note = "lesson", ""
    if row.kind == "test":
        case, practised = driving_test_rules(db, row)
        require_test_date(case, new_start)
        require_practice_car(db, practised, new_veh, new_start, new_end)
        what, note = "driving test", practice_car_note(db, practised, new_veh)
    if user.role == "learner":
        grace.end(db, row)
    old_time, old_instructor = row.starts_at, row.instructor_id
    row.starts_at = new_start
    row.ends_at = new_end
    row.instructor_id = new_inst.id
    row.vehicle_id = new_veh.id
    row.status = "scheduled"
    row.version += 1
    db.flush()
    _queue_notice(
        db,
        row,
        f"Your {what} is now on {row.starts_at.astimezone(IST):%d %b at %H:%M} IST "
        f"in {new_veh.label} with {new_inst.name}.{note}",
    )
    booking_changed(
        db,
        row,
        _diary(db, row, f"Moved from {old_time.astimezone(IST):%d %b at %H:%M}"),
        by=user,
        also=old_instructor,
    )
    return _describe_booking(db, row, clock_now=current)


def complete_booking_tx(
    db: Session,
    *,
    user,
    booking_id: str,
    feedback: dict[str, object],
    clock_now: datetime | None = None,
) -> dict[str, object]:
    """Mark a started scheduled lesson complete once with feedback."""
    row = get(db, Booking, booking_id, lock=True)
    require(
        row.kind != "test", 409, "TEST_STATUS", "Record the test result on Licences instead."
    )
    require(
        row.status in ACTIVE_BOOKING_STATUSES,
        409,
        "STALE_VERSION",
        "This booking has already changed.",
    )
    teacher = get(db, Instructor, row.instructor_id)
    require(user.role in ("owner", "receptionist") or teacher.user_id == user.id)
    require(row.kind != "test", 409, "TEST_STATUS", "Record driving test results from the licence page.")
    current = clock_now if clock_now is not None else now()
    require(
        row.starts_at <= current and row.status == "scheduled",
        409,
        "NOT_STARTED",
        "Only a started lesson can be completed.",
    )
    row.feedback = feedback
    row.status = "complete"
    row.version += 1
    db.flush()
    _queue_notice(
        db,
        row,
        f"Your instructor added notes for the {row.starts_at.astimezone(IST):%d %b %H:%M} lesson.",
    )
    return _describe_booking(db, row, clock_now=current)


def course_for_booking(db: Session, row: Booking) -> Course:
    """The course that sets duration and vehicle class for an existing booking."""
    if row.enrollment_id:
        return get(db, Course, get(db, Enrollment, row.enrollment_id).course_id)
    vehicle_class = get(db, Vehicle, row.vehicle_id).vehicle_class
    course = db.scalar(
        select(Course)
        .where(Course.vehicle_class == vehicle_class)
        .order_by(Course.lesson_minutes)
    )
    require(course is not None, 409, "SLOT_UNAVAILABLE", "Course unavailable for vehicle class.")
    return course


def replacement_vehicle(
    db: Session, row: Booking, exclude: frozenset[str] = frozenset()
) -> Vehicle | None:
    """A free, unblocked car of the same class for the booking's exact time."""
    broken = get(db, Vehicle, row.vehicle_id)
    interval = TimeInterval(starts_at=row.starts_at, ends_at=row.ends_at)
    blocks = _load_vehicle_blocks(db)
    candidates = [
        v.id
        for v in sorted(db.scalars(select(Vehicle)), key=lambda v: (len(v.label), v.label))
        if v.id != broken.id
        and v.id not in exclude
        and v.vehicle_class == broken.vehicle_class
        and v.status == "available"
        and not any(c == v.id and intervals_overlap(interval, block) for c, block in blocks)
    ]
    # Locked in ID order; preference still follows the label.
    _, locked = lock_resources(db, vehicle_ids=candidates)
    for vehicle in (locked[i] for i in candidates):
        if not has_active_conflict(
            db,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            learner_id="",
            instructor_id="",
            vehicle_id=vehicle.id,
            ignore_booking_id=row.id,
        ):
            return vehicle
    return None


def _void_extra_charge(db: Session, row: Booking) -> None:
    """Credit the charge back. The original stays, so payment history is unchanged."""
    get(db, Learner, row.learner_id, lock=True)
    charges = list(
        db.scalars(
            select(Entry).where(Entry.kind == "charge", Entry.learner_id == row.learner_id)
        )
    )
    already = {entry.data.get("reverses") for entry in charges}
    for entry in charges:
        data = entry.data
        if data.get("booking_id") != row.id or data.get("amount_paise", 0) <= 0:
            continue
        if entry.id in already:
            continue
        db.add(
            Entry(
                kind="charge",
                learner_id=row.learner_id,
                author=entry.author,
                data={
                    **data,
                    "amount_paise": -data["amount_paise"],
                    "government_paise": -data.get("government_paise", 0),
                    "gst_paise": -data.get("gst_paise", 0),
                    "description": "Cancelled: " + data["description"],
                    "reverses": entry.id,
                },
            )
        )


def _release_test_attempt(db: Session, row: Booking) -> None:
    """Cancelling a test lets reception book another date."""
    for attempt in db.scalars(select(Entry).where(Entry.kind == "attempt")):
        if attempt.data.get("booking_id") == row.id and attempt.data.get("result") == "pending":
            licence_cases.lock_licence(db, row.learner_id)
            attempt.data = {**attempt.data, "result": "cancelled"}
            case = get(db, Entry, attempt.data["licence_id"], lock=True)
            db.flush()
            case.data = {**case.data, "stage": licence_cases.stage_from_attempts(db, case)}


def practice_vehicle_id(
    db: Session,
    learner_id: str,
    vehicle_class: str,
    completed: list[Booking] | None = None,
    cars: list[Vehicle] | None = None,
) -> str | None:
    """The car of this class used for most completed lessons; the latest breaks a tie.

    Trials and tests do not count, and one substitute lesson does not change it.
    """
    if completed is None:
        lessons = db.scalars(
            select(Booking).where(
                Booking.learner_id == learner_id,
                Booking.status == "complete",
                Booking.kind.in_(("lesson", "extra")),
            )
        )
    else:
        lessons = [
            row
            for row in completed
            if row.learner_id == learner_id and row.kind in ("lesson", "extra")
        ]
    if cars is None:
        cars = db.scalars(select(Vehicle).where(Vehicle.vehicle_class == vehicle_class))
    of_class = {v.id for v in cars if v.vehicle_class == vehicle_class}
    newest_first = sorted(lessons, key=lambda row: row.starts_at, reverse=True)
    used = Counter(row.vehicle_id for row in newest_first if row.vehicle_id in of_class)
    return used.most_common(1)[0][0] if used else None


def require_practice_car(
    db: Session, car_id: str | None, vehicle: Vehicle, start: datetime, end: datetime
) -> None:
    """Another car is allowed only while the practice car is off road or blocked."""
    if not car_id or car_id == vehicle.id:
        return
    test = TimeInterval(starts_at=start, ends_at=end)
    unavailable = get(db, Vehicle, car_id).status != "available" or any(
        resource_id == car_id and intervals_overlap(test, block)
        for resource_id, block in _load_vehicle_blocks(db)
    )
    require(unavailable, 409, "PRACTICE_CAR", "Choose the learner's practice vehicle.")


def practice_car_note(db: Session, car_id: str | None, vehicle: Vehicle) -> str:
    if not car_id or car_id == vehicle.id:
        return ""
    return f" This is not {get(db, Vehicle, car_id).label}, the car you practised in."


def driving_test_rules(db: Session, row: Booking) -> tuple[dict | None, str | None]:
    """Licence dates and practice car for moving an already booked driving test."""
    attempt = next(
        (
            e
            for e in db.scalars(
                select(Entry).where(Entry.kind == "attempt", Entry.learner_id == row.learner_id)
            )
            if e.data.get("booking_id") == row.id
        ),
        None,
    )
    case = get(db, Entry, attempt.data["licence_id"]).data if attempt else None
    vehicle_class = course_for_booking(db, row).vehicle_class
    return case, practice_vehicle_id(db, row.learner_id, vehicle_class)


def require_test_date(case: dict | None, starts_at: datetime | date) -> None:
    if case is None:
        return
    day = starts_at.astimezone(IST).date() if isinstance(starts_at, datetime) else starts_at
    first, last = case["eligible_on"], case["expires_on"]
    require(
        first <= str(day) <= last,
        409,
        "TEST_DATE",
        f"Test dates run from {date.fromisoformat(first):%d %b %Y}"
        f" to {date.fromisoformat(last):%d %b %Y}.",
    )


def reserve_test(
    db: Session,
    *,
    enrollment: Enrollment,
    course: Course,
    slot_id: str,
    practice_car_id: str | None,
) -> Booking:
    """Book the driving test slot with the same checks as a lesson."""
    start, end, instructor, vehicle = _validate_and_assign_slot(
        db, learner_id=enrollment.learner_id, course=course, slot_id=slot_id
    )
    require_practice_car(db, practice_car_id, vehicle, start, end)
    row = Booking(
        enrollment_id=enrollment.id,
        learner_id=enrollment.learner_id,
        instructor_id=instructor.id,
        vehicle_id=vehicle.id,
        starts_at=start,
        ends_at=end,
        kind="test",
        status="scheduled",
        version=1,
    )
    db.add(row)
    db.flush()
    _queue_notice(
        db,
        row,
        f"Your driving test is booked for {start.astimezone(IST):%d %b at %H:%M} IST in {vehicle.label}."
        + practice_car_note(db, practice_car_id, vehicle),
    )
    booking_changed(db, row, _diary(db, row, "New driving test"))
    return row


def replacement_instructor(db: Session, row: Booking) -> Instructor | None:
    """A qualified instructor who is on shift and free for the booking's exact time.

    A lesson booked with a woman, or for a learner who asked for one, is only ever
    handed to another woman.
    """
    away = get(db, Instructor, row.instructor_id)
    car = db.get(Vehicle, row.vehicle_id)
    # Without the car or a course there is nothing to check against: leave it to reception.
    if car is None:
        return None
    course = course_for_booking(db, row)
    absences = _load_absences_by_instructor(db)
    bookings = list(db.scalars(select(Booking)))
    day = row.starts_at.astimezone(IST).date()
    load = Counter(
        b.instructor_id
        for b in bookings
        if b.status in ACTIVE_BOOKING_STATUSES and b.starts_at.astimezone(IST).date() == day
    )
    # Someone who has taught this learner before knows where they stand.
    taught = {
        b.instructor_id
        for b in bookings
        if b.learner_id == row.learner_id and b.status == "complete"
    }
    rows = {r.id: r for r in db.scalars(select(Instructor))}
    woman_only = away.gender == "female" or wants_woman(db, row.learner_id)
    ranked = rank_instructors(
        (
            _to_instructor_candidate(r, absences.get(r.id, frozenset()))
            for r in rows.values()
            if r.id != away.id and (not woman_only or r.gender == "female")
        ),
        load,
    )
    ranked.sort(key=lambda item: item.id not in taught)
    vehicle = _to_vehicle_candidate(car)
    for candidate in ranked:
        # The car is unchanged, so only the person's own eligibility matters here.
        if not resource_is_eligible(
            candidate,
            replace(vehicle, status="available"),
            course.vehicle_class,
            row.starts_at,
            row.ends_at,
        ):
            continue
        teacher = get(db, Instructor, candidate.id, lock=True)
        if not has_active_conflict(
            db,
            starts_at=row.starts_at,
            ends_at=row.ends_at,
            learner_id="",
            instructor_id=teacher.id,
            vehicle_id="",
            ignore_booking_id=row.id,
        ):
            return teacher
    return None
