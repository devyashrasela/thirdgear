from datetime import date, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Header, Query
from sqlalchemy import select

from app.core_deps import DbSession
from app.models import (
    Booking,
    Course,
    Enrollment,
    Entry,
    Instructor,
    Vehicle,
    now,
    public,
)
from app.modules.resources.schemas import (
    InstructorUpdate,
    ShiftListCreate,
    VehicleBlockCreate,
    VehicleUpdate,
)
from app.modules.scheduling.rules import TimeInterval, intervals_overlap
from app.modules.scheduling.service import search_availability
from app.scheduling import (
    ACTIVE,
    IST,
    assign,
    credits,
    describe,
    lesson_context,
    notify,
    once,
    roster,
)
from app.schemas import Asset, Book, Change, Completion, Event, Incident, Teacher
from app.security import Current, get, office, require

router = APIRouter(tags=["Operations"])
Key = Annotated[str, Header(alias="Idempotency-Key")]


def _validate_non_overlapping_shifts(shifts: list[list[str]]) -> None:
    ordered = sorted(shifts, key=lambda pair: (pair[0], pair[1]))
    for idx in range(1, len(ordered)):
        prev_end = ordered[idx - 1][1]
        cur_start = ordered[idx][0]
        require(
            cur_start >= prev_end,
            422,
            "SHIFT_OVERLAP",
            "Shift windows cannot overlap.",
        )


def _can_read_instructor(user, instructor: Instructor) -> bool:
    return user.role in ("owner", "receptionist") or (
        user.role == "instructor" and instructor.user_id == user.id
    )


@router.get("/availability", operation_id="getAvailability")
def availability(
    db: DbSession,
    user: Current,
    enrollment_id: str,
    date: date,
    start: Annotated[time, Query(alias="from")] = time(6),
    end: Annotated[time, Query(alias="to")] = time(20),
    preference: str | None = None,
):
    en, course = lesson_context(db, user, enrollment_id)
    return {
        "slots": search_availability(
            db,
            learner_id=en.learner_id,
            course=course,
            day=date,
            earliest=start,
            latest=end,
            gender_preference=preference,
        )
    }


@router.get("/schedule")
@router.get("/bookings")
def bookings(db: DbSession, user: Current):
    return {"items": [describe(db, r) for r in db.scalars(roster(db, user))]}


@router.get("/bookings/{booking_id}")
def detail(booking_id: str, db: DbSession, user: Current):
    row = db.scalar(roster(db, user).where(Booking.id == booking_id))
    require(row, 404, "NOT_FOUND", "Booking not found.")
    return describe(db, row)


@router.post("/bookings", status_code=201, operation_id="createBooking")
def reserve(body: Book, db: DbSession, user: Current, key: Key):
    def work():
        en, course = lesson_context(db, user, body.enrollment_id, True)
        require(credits(db, en) > 0, 409, "NO_CREDITS", "Course credits are exhausted.")
        row = Booking(
            enrollment_id=en.id,
            learner_id=en.learner_id,
            pickup_requested=body.pickup_requested,
        )
        assign(db, row, course, body.slot_id)
        notify(
            db,
            row,
            "Your driving lesson is booked for "
            + row.starts_at.astimezone(IST).strftime("%d %b at %H:%M IST"),
        )
        return {**describe(db, row), "remaining_unreserved": credits(db, en)}

    return once(db, user.id, key, ["book", body.model_dump()], work)


@router.post("/bookings/{booking_id}/{action}")
def update_booking(
    booking_id: str,
    action: str,
    body: Change | Completion,
    db: DbSession,
    user: Current,
    key: Key,
):
    def work():
        row = get(db, Booking, booking_id, True)
        require(row.status in ACTIVE, 409, "STALE_VERSION", "This booking has already changed.")
        if action == "complete" and isinstance(body, Completion):
            teacher = get(db, Instructor, row.instructor_id)
            require(user.role in ("owner", "receptionist") or teacher.user_id == user.id)
            require(
                row.starts_at <= now() and row.status == "scheduled",
                409,
                "NOT_STARTED",
                "Only a started lesson can be completed.",
            )
            row.feedback = body.model_dump()
            row.status = "complete"
        else:
            require(isinstance(body, Change), 422, "INVALID_INPUT", "Supply the booking version.")
            require(
                user.role in ("owner", "receptionist")
                or (user.role == "learner" and user.learner_id == row.learner_id)
            )
            require(row.version == body.expected_version, 409, "STALE_VERSION", "Refresh the booking.")
            cost = int(
                row.kind == "lesson"
                and row.starts_at - now() < timedelta(hours=3)
                and row.status != "needs_reassignment"
            )
            if action == "cancel":
                require(
                    body.accepted_credit_cost == cost,
                    409,
                    "CONFIRMATION_CHANGED",
                    "Confirm the current cancellation cost.",
                )
                row.status = "late_cancelled" if cost else "cancelled"
            elif action in ("reschedule", "reassign"):
                if action == "reassign":
                    office(user)
                require(
                    not cost or user.role != "learner",
                    409,
                    "LATE_MOVE",
                    "Contact reception for a late change.",
                )
                course = (
                    get(db, Course, get(db, Enrollment, row.enrollment_id).course_id)
                    if row.enrollment_id
                    else db.scalar(
                        select(Course)
                        .where(Course.vehicle_class == get(db, Vehicle, row.vehicle_id).vehicle_class)
                        .order_by(Course.lesson_minutes)
                    )
                )
                assign(db, row, course, body.slot_id)
            else:
                require(False, 404, "NOT_FOUND", "Unknown booking action.")
        row.version += 1
        notify(
            db,
            row,
            f"Lesson update: {action} for {row.starts_at.astimezone(IST):%d %b %H:%M}.",
        )
        return describe(db, row)

    return once(db, user.id, key, [action, booking_id, body.model_dump()], work)


@router.get("/vehicles", operation_id="listVehicles")
def fleet(db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    return {"items": [public(x) for x in db.scalars(select(Vehicle).order_by(Vehicle.label))]}


@router.get("/vehicles/{vehicle_id}", operation_id="getVehicle")
def vehicle_detail(vehicle_id: str, db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    return public(get(db, Vehicle, vehicle_id))


@router.post("/vehicles", status_code=201, operation_id="createVehicle")
def vehicle(body: Asset, db: DbSession, user: Current):
    office(user)
    existing = db.scalar(select(Vehicle).where(Vehicle.label == body.label))
    require(existing is None, 409, "DUPLICATE_VEHICLE", "Vehicle label already exists.")
    row = Vehicle(**body.model_dump())
    db.add(row)
    db.commit()
    return public(row)


@router.patch("/vehicles/{vehicle_id}", operation_id="updateVehicle")
def update_vehicle(vehicle_id: str, body: VehicleUpdate, db: DbSession, user: Current):
    office(user)
    row = get(db, Vehicle, vehicle_id, True)
    updates = body.model_dump(exclude_unset=True)
    if "label" in updates and updates["label"] != row.label:
        existing = db.scalar(select(Vehicle).where(Vehicle.label == updates["label"]))
        require(existing is None, 409, "DUPLICATE_VEHICLE", "Vehicle label already exists.")
    for field, value in updates.items():
        setattr(row, field, value)
    db.commit()
    return public(row)


@router.get("/vehicles/{vehicle_id}/blocks", operation_id="listVehicleBlocks")
def list_vehicle_blocks(vehicle_id: str, db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    get(db, Vehicle, vehicle_id)
    rows = db.scalars(
        select(Entry).where(Entry.kind == "vehicle_block", Entry.vehicle_id == vehicle_id)
    )
    return {"items": [public(row) for row in rows]}


@router.post("/vehicles/{vehicle_id}/blocks", status_code=201, operation_id="createVehicleBlock")
def create_vehicle_block(
    vehicle_id: str, body: VehicleBlockCreate, db: DbSession, user: Current
):
    office(user)
    car = get(db, Vehicle, vehicle_id, True)
    block_interval = TimeInterval(starts_at=body.starts_at, ends_at=body.ends_at)
    entry = Entry(
        kind="vehicle_block",
        vehicle_id=car.id,
        author=user.id,
        data={
            "starts_at": body.starts_at.isoformat(),
            "ends_at": body.ends_at.isoformat(),
            "reason": body.reason,
        },
    )
    db.add(entry)
    candidates = db.scalars(
        select(Booking)
        .where(Booking.vehicle_id == car.id, Booking.status == "scheduled")
        .with_for_update()
    )
    affected = [
        b
        for b in candidates
        if intervals_overlap(
            block_interval, TimeInterval(starts_at=b.starts_at, ends_at=b.ends_at)
        )
    ]
    disrupt(
        db,
        affected,
        "Your vehicle is unavailable during this time. Reception is arranging a replacement.",
    )
    db.commit()
    return public(entry)


@router.get("/instructors", operation_id="listInstructors")
def teachers(db: DbSession, user: Current):
    office(user)
    return {"items": [public(x) for x in db.scalars(select(Instructor).order_by(Instructor.name))]}


@router.get("/instructors/{instructor_id}", operation_id="getInstructor")
def teacher_detail(instructor_id: str, db: DbSession, user: Current):
    row = get(db, Instructor, instructor_id)
    require(_can_read_instructor(user, row))
    return public(row)


@router.post("/instructors", status_code=201, operation_id="createInstructor")
def teacher(body: Teacher, db: DbSession, user: Current):
    office(user)
    row = Instructor(**body.model_dump())
    db.add(row)
    db.commit()
    return public(row)


@router.patch("/instructors/{instructor_id}", operation_id="updateInstructor")
def update_teacher(instructor_id: str, body: InstructorUpdate, db: DbSession, user: Current):
    office(user)
    row = get(db, Instructor, instructor_id, True)
    updates = body.model_dump(exclude_unset=True)
    if "shifts" in updates and updates["shifts"] is not None:
        shift_pairs = [item.as_pair() for item in body.shifts or []]
        _validate_non_overlapping_shifts(shift_pairs)
        updates["shifts"] = shift_pairs
    for field, value in updates.items():
        setattr(row, field, value)
    db.commit()
    return public(row)


@router.get("/instructors/{instructor_id}/shifts", operation_id="listInstructorShifts")
def list_shifts(instructor_id: str, db: DbSession, user: Current):
    row = get(db, Instructor, instructor_id)
    require(_can_read_instructor(user, row))
    return {"instructor_id": row.id, "shifts": row.shifts}


@router.post("/instructors/{instructor_id}/shifts", operation_id="updateInstructorShifts")
def replace_shifts(instructor_id: str, body: ShiftListCreate, db: DbSession, user: Current):
    office(user)
    row = get(db, Instructor, instructor_id, True)
    shift_pairs = [item.as_pair() for item in body.shifts]
    _validate_non_overlapping_shifts(shift_pairs)
    row.shifts = shift_pairs
    db.commit()
    return {"instructor_id": row.id, "shifts": row.shifts}


@router.get("/instructors/{instructor_id}/absences", operation_id="listInstructorAbsences")
def list_absences(instructor_id: str, db: DbSession, user: Current):
    row = get(db, Instructor, instructor_id)
    require(_can_read_instructor(user, row))
    rows = db.scalars(
        select(Entry).where(Entry.kind == "absence", Entry.instructor_id == instructor_id)
    )
    return {"items": [public(entry) for entry in rows]}


def disrupt(db, rows, message):
    for row in rows:
        row.status = "needs_reassignment"
        row.version += 1
        notify(db, row, message)


@router.post("/vehicles/{vehicle_id}/incidents")
def breakdown(vehicle_id: str, body: Incident, db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    car = get(db, Vehicle, vehicle_id, True)
    car.status = "garage"
    incident = Entry(
        kind="incident",
        vehicle_id=car.id,
        author=user.id,
        data={"reason": body.reason, "status": "open"},
    )
    db.add(incident)
    disrupt(
        db,
        db.scalars(
            select(Booking)
            .where(
                Booking.vehicle_id == car.id,
                Booking.ends_at > now(),
                Booking.status == "scheduled",
            )
            .with_for_update()
        ),
        "Your vehicle is unavailable. Reception is arranging a replacement.",
    )
    db.commit()
    return public(incident)


@router.post("/incidents/{incident_id}/resolve")
def resolve(incident_id: str, db: DbSession, user: Current):
    office(user)
    entry = get(db, Entry, incident_id, True)
    require(entry.kind == "incident")
    car = get(db, Vehicle, entry.vehicle_id, True)
    entry.data = {**entry.data, "status": "resolved"}
    db.flush()
    if not any(
        e.data["status"] == "open"
        for e in db.scalars(
            select(Entry).where(Entry.vehicle_id == car.id, Entry.kind == "incident")
        )
    ):
        car.status = "available"
    db.commit()
    return public(car)


@router.post("/vehicles/{vehicle_id}/{category}")
def fleet_entry(vehicle_id: str, category: str, body: Event, db: DbSession, user: Current):
    office(user)
    require(category in ("costs", "fines"))
    get(db, Vehicle, vehicle_id)
    data = body.model_dump(mode="json")
    if category == "fines" and body.occurred_at:
        match = db.scalar(
            select(Booking).where(
                Booking.vehicle_id == vehicle_id,
                Booking.starts_at <= body.occurred_at,
                Booking.ends_at > body.occurred_at,
                Booking.status.in_(("scheduled", "complete")),
            )
        )
        data["possible_booking_id"] = match.id if match else None
    row = Entry(kind=category, vehicle_id=vehicle_id, author=user.id, data=data)
    db.add(row)
    db.commit()
    return public(row)


@router.post("/instructors/{instructor_id}/absences")
def absence(instructor_id: str, date: date, db: DbSession, user: Current):
    office(user)
    get(db, Instructor, instructor_id, True)
    existing = [
        entry
        for entry in db.scalars(
            select(Entry).where(Entry.kind == "absence", Entry.instructor_id == instructor_id)
        )
        if entry.data.get("date") == str(date)
    ]
    if not existing:
        db.add(
            Entry(
                kind="absence",
                instructor_id=instructor_id,
                author=user.id,
                data={"date": str(date)},
            )
        )
    disrupt(
        db,
        (
            b
            for b in db.scalars(
                select(Booking)
                .where(
                    Booking.instructor_id == instructor_id,
                    Booking.status == "scheduled",
                )
                .with_for_update()
            )
            if b.starts_at.astimezone(IST).date() == date
        ),
        "Your instructor is absent. Reception will update the timetable.",
    )
    db.commit()
    return {"status": "recorded"}
