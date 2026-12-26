from contextlib import nullcontext
from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core_deps import DbSession
from app.jobs.reminders import enqueue_due_notices
from app.models import (
    Booking,
    Course,
    Enquiry,
    Entry,
    Instructor,
    Learner,
    Link,
    Notice,
    User,
    Vehicle,
    now,
    public,
)
from app.modules.fleet.fines import (
    SWAP_KIND,
    drove,
    fine_status,
    fine_view,
    lesson_in_car,
    swaps_by_booking,
)
from app.modules.fleet.papers import (
    FIELDS,
    REPEAT_BREAKDOWNS,
    all_papers,
    due_dates,
    entry_day,
    save_papers,
)
from app.modules.fleet.schemas import FineAttributionUpdate
from app.modules.licences.rules import expiry_alert_level
from app.modules.notifications.email import email_configured, send_due_emails
from app.modules.notifications.service import (
    ack_notification,
    claim_notifications,
    list_notifications,
    mark_notification_read,
)
from app.modules.notifications.staff import alert, alerts_for, office_ids, tell
from app.modules.operational_reports.service import instructor_pay_report, save_pay_rate
from app.modules.resources.schemas import (
    InstructorUpdate,
    ShiftListCreate,
    VehicleBlockCreate,
    VehicleUpdate,
)
from app.modules.scheduling.auto import (
    SchedulerSettings,
    book_learner,
    email_queued,
    get_scheduler_settings,
    recent_runs,
    run_schedule,
    save_scheduler_settings,
)
from app.modules.scheduling.preferences import (
    LessonPreferences,
    get_preferences,
    instructor_gender,
    save_preferences,
)
from app.modules.scheduling.rules import TimeInterval, intervals_overlap
from app.modules.scheduling.service import (
    EXCLUSION_SQLSTATE,
    _lapsed_intervals,
    cancel_booking_tx,
    complete_booking_tx,
    course_for_booking,
    create_booking_tx,
    driving_test_rules,
    instructor_away,
    lock_vehicle_class,
    move_booking_tx,
    practice_car_note,
    practice_vehicle_id,
    replacement_instructor,
    replacement_vehicle,
    require_test_date,
    run_idempotent,
    search_availability,
)
from app.scheduling import (
    IST,
    describe,
    lesson_context,
    notify,
    roster,
)
from app.schemas import Asset, Book, Change, Completion, Event, Incident, Teacher
from app.security import Current, channel, get, office, require

router = APIRouter(tags=["Operations"])
MAX_LEAVE_DAYS = 60
Key = Annotated[str, Header(alias="Idempotency-Key")]
OptionalKey = Annotated[str | None, Header(alias="Idempotency-Key")]
AgentKey = Annotated[str, Header(alias="X-Agent-Key")]


class ClaimNotificationsRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    lease_seconds: int = Field(default=60, ge=10, le=600)


class AckNotificationRequest(BaseModel):
    delivered: bool
    error: str | None = Field(default=None, max_length=250)


class ReviewCreateRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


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
    instructor_id: str | None = None,
):
    en, course = lesson_context(db, user, enrollment_id)
    gender = instructor_gender(db, en.learner_id, preference)
    return {
        "slots": search_availability(
            db,
            learner_id=en.learner_id,
            course=course,
            day=date,
            earliest=start,
            latest=end,
            gender_preference=gender,
            instructor_id=instructor_id,
        ),
        "woman_only": gender == "female",
    }


@router.get("/learners/{learner_id}/preferences", operation_id="getLearnerPreferences")
def learner_preferences(learner_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Learner, learner_id)
    return {"preferences": get_preferences(db, learner_id)}


@router.put("/learners/{learner_id}/preferences", operation_id="updateLearnerPreferences")
def update_learner_preferences(
    learner_id: str,
    body: LessonPreferences,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
):
    office(user)
    saved = save_preferences(db, learner_id, body, author=user.id)
    db.commit()
    schedule = book_learner(db, learner_id)
    background.add_task(email_queued, request.app)
    return {"preferences": saved, "schedule": schedule}


@router.get("/me/preferences", operation_id="getMyPreferences")
def my_preferences(db: DbSession, user: Current):
    require(user.role == "learner" and user.learner_id)
    return {"preferences": get_preferences(db, user.learner_id)}


@router.put("/me/preferences", operation_id="updateMyPreferences")
def update_my_preferences(
    body: LessonPreferences,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
):
    require(user.role == "learner" and user.learner_id)
    saved = save_preferences(db, user.learner_id, body, author=user.id)
    db.commit()
    schedule = book_learner(db, user.learner_id)
    background.add_task(email_queued, request.app)
    return {"preferences": saved, "schedule": schedule}


@router.get("/schedule")
@router.get("/bookings")
def bookings(
    db: DbSession,
    user: Current,
    start: date | None = None,
    end: date | None = None,
    instructor_id: str | None = None,
    learner_id: str | None = None,
    status: str | None = None,
):
    """The bookings this user may see, for whole IST days from `start` to `end` if given."""
    stmt = roster(db, user)
    if start:
        require(end is None or start <= end, 422, "INVALID_DATE", "Choose a valid period.")
        stmt = stmt.where(Booking.ends_at > datetime.combine(start, time(), IST))
    if end:
        stmt = stmt.where(
            Booking.starts_at < datetime.combine(end + timedelta(days=1), time(), IST)
        )
    if instructor_id:
        stmt = stmt.where(Booking.instructor_id == instructor_id)
    if learner_id:
        stmt = stmt.where(Booking.learner_id == learner_id)
    if status:
        stmt = stmt.where(Booking.status == status)
    rows = list(db.scalars(stmt))
    # Held here so `describe` finds them in the session instead of querying one by one.
    people = [
        *db.scalars(select(Learner).where(Learner.id.in_({r.learner_id for r in rows}))),
        *db.scalars(select(Instructor)),
        *db.scalars(select(Vehicle)),
    ]
    found = {"items": [describe(db, r, viewer=user) for r in rows]}
    del people
    if start and user.role != "learner":
        mine = None if user.role != "instructor" else _instructor_ids(db, user)
        found["leave"] = [
            {"instructor_id": e.instructor_id, "date": e.data["date"]}
            for e in db.scalars(select(Entry).where(Entry.kind == "absence"))
            if str(start) <= e.data["date"] <= str(end or e.data["date"])
            and (mine is None or e.instructor_id in mine)
        ]
    return found


@router.get("/schedule/settings", operation_id="getScheduleSettings")
def schedule_settings(db: DbSession, user: Current):
    office(user)
    return get_scheduler_settings(db)


@router.put("/schedule/settings", operation_id="updateScheduleSettings")
def update_schedule_settings(body: SchedulerSettings, db: DbSession, user: Current):
    office(user)
    save_scheduler_settings(db, body, author=user.id)
    db.commit()
    return body


@router.get("/schedule/runs", operation_id="listScheduleRuns")
def schedule_runs(db: DbSession, user: Current):
    office(user)
    return {"items": recent_runs(db)}


@router.post("/schedule/preview", operation_id="previewScheduleRun")
def preview_schedule(db: DbSession, user: Current):
    office(user)
    return run_schedule(db, trigger="manual", author=user.id, preview=True)


@router.post("/schedule/runs", status_code=201, operation_id="createScheduleRun")
def create_schedule_run(
    request: Request, db: DbSession, user: Current, key: Key, background: BackgroundTasks
):
    office(user)
    result = run_idempotent(
        db,
        actor_id=user.id,
        key=key,
        payload=["schedule-run"],
        work=lambda: run_schedule(db, trigger="manual", author=user.id),
    )
    _email_later(request, background)
    return result


@router.get("/bookings/{booking_id}")
def detail(booking_id: str, db: DbSession, user: Current):
    row = db.scalar(roster(db, user).where(Booking.id == booking_id))
    require(row, 404, "NOT_FOUND", "Booking not found.")
    return describe(db, row, viewer=user)


@router.post("/bookings", status_code=201, operation_id="createBooking")
def reserve(
    body: Book,
    request: Request,
    db: DbSession,
    user: Current,
    key: Key,
    background: BackgroundTasks,
):
    _email_later(request, background)
    return run_idempotent(
        db,
        actor_id=user.id,
        key=key,
        payload=["book", body.model_dump()],
        work=lambda: create_booking_tx(
            db,
            user=user,
            gst_rate_percent=request.app.state.settings.gst_rate_percent,
            enrollment_id=body.enrollment_id,
            slot_id=body.slot_id,
            pickup_requested=body.pickup_requested,
            accept_extra_paise=body.accept_extra_paise,
        ),
    )


@router.post("/bookings/{booking_id}/{action}")
def update_booking(
    booking_id: str,
    action: str,
    body: Change | Completion,
    request: Request,
    db: DbSession,
    user: Current,
    key: Key,
    background: BackgroundTasks,
):
    # Runs after the response, and not at all if the change is refused.
    _email_later(request, background)

    def work():
        if action == "complete":
            require(isinstance(body, Completion), 422, "INVALID_INPUT", "Supply lesson feedback.")
            return complete_booking_tx(
                db,
                user=user,
                booking_id=booking_id,
                feedback=body.model_dump(),
            )
        require(isinstance(body, Change), 422, "INVALID_INPUT", "Supply the booking version.")
        if action == "cancel":
            return cancel_booking_tx(
                db,
                user=user,
                booking_id=booking_id,
                expected_version=body.expected_version,
                accepted_credit_cost=body.accepted_credit_cost,
            )
        if action in ("reschedule", "reassign"):
            require(body.slot_id, 422, "INVALID_SLOT", "Select a replacement slot.")
            return move_booking_tx(
                db,
                user=user,
                booking_id=booking_id,
                expected_version=body.expected_version,
                slot_id=body.slot_id,
                action=action,
            )
        require(False, 404, "NOT_FOUND", "Unknown booking action.")

    return run_idempotent(
        db,
        actor_id=user.id,
        key=key,
        payload=[action, booking_id, body.model_dump()],
        work=work,
    )


@router.get("/vehicles", operation_id="listVehicles")
def fleet(db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    return {"items": [public(x) for x in db.scalars(select(Vehicle).order_by(Vehicle.label))]}


@router.get("/vehicles/{vehicle_id}", operation_id="getVehicle")
def vehicle_detail(vehicle_id: str, db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    row = public(get(db, Vehicle, vehicle_id))
    if user.role == "instructor":
        return row
    return {**row, "papers": all_papers(db).get(vehicle_id, {})}


def _require_new_label(db, label: str, vehicle_id: str | None = None) -> None:
    """Names differing only in capitals are the same car to the office."""
    taken = any(
        v.id != vehicle_id and v.label.casefold() == label.casefold()
        for v in db.scalars(select(Vehicle))
    )
    require(not taken, 409, "DUPLICATE_VEHICLE", "Vehicle label already exists.")


def _commit_vehicle(db) -> None:
    # A second submit of the same name can pass the check above before either is saved.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        require(False, 409, "DUPLICATE_VEHICLE", "Vehicle label already exists.")


def _require_new_registration(db, number: str, vehicle_id: str) -> None:
    def plain(value) -> str:
        return "".join(c for c in (value or "") if c.isalnum()).casefold()

    taken = plain(number) and any(
        other != vehicle_id and plain(data.get("registration_number")) == plain(number)
        for other, data in all_papers(db).items()
    )
    require(
        not taken,
        409,
        "DUPLICATE_REGISTRATION",
        "Another vehicle already has that registration number.",
    )


def _lessons_to_flag(db, car: Vehicle, *, all_of_them: bool) -> list[Booking]:
    """Booked future lessons this car can no longer take."""
    current = now()
    lapsed = [
        block
        for vehicle_id, block in _lapsed_intervals(db, today=current.astimezone(IST).date())
        # Only dates already past: a date still ahead is normally renewed in time.
        if vehicle_id == car.id and block.starts_at <= current
    ]
    rows = db.scalars(
        select(Booking)
        .where(Booking.vehicle_id == car.id, Booking.status == "scheduled")
        .order_by(Booking.starts_at)
        .with_for_update()
    )
    return [
        b
        for b in rows
        if b.starts_at > current
        and (
            all_of_them
            or any(
                intervals_overlap(TimeInterval(starts_at=b.starts_at, ends_at=b.ends_at), block)
                for block in lapsed
            )
        )
    ]


@router.post("/vehicles", status_code=201, operation_id="createVehicle")
def vehicle(body: Asset, db: DbSession, user: Current):
    office(user)
    _require_new_label(db, body.label)
    row = Vehicle(**body.model_dump())
    db.add(row)
    _commit_vehicle(db)
    return public(row)


@router.patch("/vehicles/{vehicle_id}", operation_id="updateVehicle")
def update_vehicle(
    vehicle_id: str,
    body: VehicleUpdate,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
):
    office(user)
    lock_vehicle_class(db, get(db, Vehicle, vehicle_id).vehicle_class)
    row = get(db, Vehicle, vehicle_id, True)
    updates = body.model_dump(exclude_unset=True)
    if updates.get("label") and updates["label"].casefold() != row.label.casefold():
        _require_new_label(db, updates["label"], row.id)
    require(
        updates.get("status") != "available" or not _open_incidents(db, row.id),
        409,
        "BREAKDOWN_OPEN",
        "A breakdown is open. Mark it repaired first.",
    )
    off_road = updates.get("status") not in (None, "available", row.status)
    reclassed = updates.get("vehicle_class") not in (None, row.vehicle_class)
    redated = any(field.endswith("_due") for field in updates)
    papers = {k: updates.pop(k) for k in FIELDS if k in updates}
    if papers.get("registration_number"):
        _require_new_registration(db, papers["registration_number"], row.id)
    for field, value in updates.items():
        if value is not None or field not in ("label", "vehicle_class", "status"):
            setattr(row, field, value)
    if papers:
        save_papers(db, row.id, papers, user.id)
    flagged = []
    if off_road or reclassed or redated:
        db.flush()
        flagged = _lessons_to_flag(db, row, all_of_them=off_road or reclassed)
        flag_for_reassignment(db, user, row, flagged)
    _commit_vehicle(db)
    if flagged:
        _email_later(request, background)
    return {**public(row), "papers": all_papers(db).get(row.id, {}), "flagged": len(flagged)}


@router.get("/vehicles/{vehicle_id}/blocks", operation_id="listVehicleBlocks")
def list_vehicle_blocks(vehicle_id: str, db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    get(db, Vehicle, vehicle_id)
    rows = db.scalars(
        select(Entry).where(Entry.kind == "vehicle_block", Entry.vehicle_id == vehicle_id)
    )
    ordered = sorted(
        (row for row in rows if not row.data.get("cancelled_at")),
        key=lambda row: (row.data["starts_at"], row.id),
    )
    return {"items": [public(row) for row in ordered]}


@router.post("/vehicles/{vehicle_id}/blocks", status_code=201, operation_id="createVehicleBlock")
def create_vehicle_block(
    vehicle_id: str,
    body: VehicleBlockCreate,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
    key: OptionalKey = None,
):
    office(user)

    def work():
        lock_vehicle_class(db, get(db, Vehicle, vehicle_id).vehicle_class)
        car = get(db, Vehicle, vehicle_id, True)
        require(body.ends_at > now(), 422, "INVALID_DATE", "That time has already passed.")
        block_interval = TimeInterval(starts_at=body.starts_at, ends_at=body.ends_at)
        existing = db.scalars(
            select(Entry).where(Entry.kind == "vehicle_block", Entry.vehicle_id == car.id)
        )
        require(
            not any(
                intervals_overlap(
                    block_interval,
                    TimeInterval(
                        starts_at=datetime.fromisoformat(e.data["starts_at"]),
                        ends_at=datetime.fromisoformat(e.data["ends_at"]),
                    ),
                )
                for e in existing
                if not e.data.get("cancelled_at")
            ),
            409,
            "BLOCK_OVERLAP",
            "This vehicle is already blocked for part of that time.",
        )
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
            .where(
                Booking.vehicle_id == car.id,
                Booking.status.in_(("scheduled", "in_progress")),
            )
            .with_for_update()
        )
        affected = [
            b
            for b in candidates
            if b.ends_at > now()
            and intervals_overlap(
                block_interval, TimeInterval(starts_at=b.starts_at, ends_at=b.ends_at)
            )
        ]
        db.flush()
        changes = move_to_another_car(db, affected)
        tell_staff(
            db,
            user,
            car,
            changes,
            dedupe=f"block:{entry.id}",
            headline=f"{car.label} is booked for maintenance from "
            f"{body.starts_at.astimezone(IST):%d %b %H:%M}: {body.reason}.",
        )
        db.flush()
        return public(entry)

    if key:
        result = run_idempotent(
            db,
            actor_id=user.id,
            key=key,
            payload=["block", vehicle_id, body.model_dump()],
            work=work,
        )
    else:
        result = work()
        db.commit()
    _email_later(request, background)
    return result


@router.post(
    "/vehicles/{vehicle_id}/blocks/{block_id}/cancel", operation_id="cancelVehicleBlock"
)
def cancel_vehicle_block(vehicle_id: str, block_id: str, db: DbSession, user: Current):
    """Free the time again. Lessons already moved or flagged stay as they are."""
    office(user)
    entry = get(db, Entry, block_id, True)
    require(
        entry.kind == "vehicle_block" and entry.vehicle_id == vehicle_id,
        404,
        "NOT_FOUND",
        "Block not found.",
    )
    if not entry.data.get("cancelled_at"):
        entry.data = {**entry.data, "cancelled_at": now().isoformat(), "cancelled_by": user.id}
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


class PayRate(BaseModel):
    # Null goes back to the default rate used in reports.
    hourly_rate_paise: int | None = Field(gt=0, le=500_000)


@router.put("/instructors/{instructor_id}/pay-rate", operation_id="setInstructorPayRate")
def set_pay_rate(instructor_id: str, body: PayRate, db: DbSession, user: Current):
    require(user.role == "owner")
    save_pay_rate(db, instructor_id, body.hourly_rate_paise, user.id)
    db.commit()
    return {"instructor_id": instructor_id, "hourly_rate_paise": body.hourly_rate_paise}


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


def _switch_car(db, row) -> Vehicle | None:
    """Put the booking in a free car, trying the next one if it is taken meanwhile."""
    away = instructor_away(db, row)
    taken: set[str] = set()
    savepoint = getattr(db, "begin_nested", nullcontext)
    while True:
        new = replacement_vehicle(db, row, frozenset(taken))
        if new is None:
            return None
        try:
            with savepoint():
                row.vehicle_id = new.id
                # A new car does not bring an absent instructor back.
                row.status = "needs_reassignment" if away else "scheduled"
                row.version += 1
                db.flush()
            return new
        except IntegrityError as exc:
            if getattr(exc.orig, "sqlstate", "") != EXCLUSION_SQLSTATE:
                raise
            taken.add(new.id)


def _change(db, row, from_label: str, to_label: str | None) -> dict[str, object]:
    learner = db.get(Learner, row.learner_id)
    teacher = db.get(Instructor, row.instructor_id)
    return {
        "booking_id": row.id,
        "learner_name": learner.name if learner else "Learner",
        "learner_phone": learner.phone if learner else "",
        "instructor_id": row.instructor_id,
        "instructor_name": teacher.name if teacher else "Instructor",
        "starts_at": row.starts_at.isoformat(),
        "from_vehicle": from_label,
        "to_vehicle": to_label,
    }


def flag_for_reassignment(db, user, car, rows) -> None:
    """Leave each lesson for reception or the scheduler to re-place, at no cost to the learner."""
    changes = []
    for row in rows:
        row.status = "needs_reassignment"
        row.version += 1
        what = {"test": "driving test", "trial": "trial lesson"}.get(row.kind, "lesson")
        db.add(
            Notice(
                learner_id=row.learner_id,
                dedupe=f"breakdown:{row.id}:{row.version}",
                message=f"{car.label} is unavailable for your "
                f"{row.starts_at.astimezone(IST):%d %b at %H:%M} IST {what}. "
                "Reception is arranging a replacement.",
                status="pending",
            )
        )
        changes.append(_change(db, row, car.label, None))
    if changes:
        tell_staff(
            db,
            user,
            car,
            changes,
            dedupe=f"vehicle:{rows[0].id}:{rows[0].version}",
            headline=f"{car.label} can no longer take some booked lessons.",
        )


def move_to_another_car(db, rows, *, at: datetime | None = None) -> list[dict[str, object]]:
    """Give each affected lesson another free car and tell the learner.

    Instructor and time stay the same. Lessons with no free car are flagged for reception.
    """
    changes = []
    swaps = swaps_by_booking(db)
    for row in list(rows):
        left_at = at or now()
        # Never earlier than a previous swap, which would reorder the lesson's history.
        if swaps.get(row.id):
            left_at = max(left_at, swaps[row.id][-1][0])
        old = get(db, Vehicle, row.vehicle_id)
        what = {"test": "driving test", "trial": "trial lesson"}.get(row.kind, "lesson")
        when = f"{row.starts_at.astimezone(IST):%d %b at %H:%M} IST"
        new = _switch_car(db, row)
        if new:
            message = f"{old.label} is unavailable. Your {when} {what} is now in {new.label}, "
            message += (
                "at the same time. Reception is still arranging your instructor."
                if row.status == "needs_reassignment"
                else "same time and instructor."
            )
            if row.kind == "test":
                practised = practice_vehicle_id(db, row.learner_id, old.vehicle_class)
                message += practice_car_note(db, practised, new)
        else:
            row.status = "needs_reassignment"
            row.version += 1
            message = (
                f"{old.label} is unavailable for your {when} {what}. "
                "Reception is arranging a replacement."
            )
        # Keeps the car a lesson was in before now, for tracing fines.
        db.add(
            Entry(
                kind=SWAP_KIND,
                vehicle_id=old.id,
                author="system",
                data={"booking_id": row.id, "at": left_at.isoformat()},
            )
        )
        # The prefix is what gets these emailed as well as sent on Telegram.
        db.add(
            Notice(
                learner_id=row.learner_id,
                dedupe=f"breakdown:{row.id}:{row.version}",
                message=message,
                status="pending",
            )
        )
        changes.append(_change(db, row, old.label, new.label if new else None))
    return changes


def cover_absence(db, rows) -> dict[str, int]:
    """Hand each lesson of an absent instructor to a free colleague and tell the learner.

    Time and car stay the same. Lessons nobody can take are flagged for reception.
    """
    moved = flagged = 0
    for row in list(rows):
        new = replacement_instructor(db, row)
        when = f"{row.starts_at.astimezone(IST):%d %b at %H:%M} IST"
        row.version += 1
        if new:
            row.instructor_id = new.id
            row.status = "scheduled"
            db.flush()
            moved += 1
            notify(
                db,
                row,
                f"Your instructor is away. Your {when} lesson is now with {new.name}, "
                "same time and car.",
            )
            tell(
                db,
                new.user_id,
                dedupe=f"booking:{row.id}:{row.version}",
                message=f"You are covering a lesson on {when} in "
                f"{get(db, Vehicle, row.vehicle_id).label}.",
            )
        else:
            row.status = "needs_reassignment"
            flagged += 1
            notify(
                db,
                row,
                f"Your instructor is away for your {when} lesson. Reception is arranging a replacement.",
            )
    return {"reassigned": moved, "needs_reassignment": flagged}


def tell_staff(db, user, car, changes, *, dedupe: str, headline: str) -> None:
    """Alert the office and each affected instructor. No learner details are included."""
    moved = sum(1 for c in changes if c["to_vehicle"])
    alert(
        db,
        user_ids=office_ids(db),
        dedupe=dedupe,
        message=f"{headline} {moved} lesson(s) moved to another car, "
        f"{len(changes) - moved} need one.",
        vehicle_id=car.id,
        author=user.id,
    )
    for instructor_id in dict.fromkeys(c["instructor_id"] for c in changes):
        teacher = db.get(Instructor, instructor_id)
        if not teacher or not teacher.user_id:
            continue
        lessons = "; ".join(
            f"{datetime.fromisoformat(c['starts_at']).astimezone(IST):%d %b %H:%M} "
            + (f"now in {c['to_vehicle']}" if c["to_vehicle"] else "has no car yet")
            for c in changes
            if c["instructor_id"] == instructor_id
        )
        alert(
            db,
            user_ids=[teacher.user_id],
            dedupe=dedupe,
            message=f"{headline} Your lessons: {lessons}.",
            vehicle_id=car.id,
            author=user.id,
        )


def _instructor_ids(db, user) -> set[str]:
    return {r.id for r in db.scalars(select(Instructor).where(Instructor.user_id == user.id))}


def incident_view(db, user, entry: Entry, stranded: list[Booking]) -> dict[str, object]:
    """One incident as this user may see it.

    Instructors get only their own lessons, with a learner's phone only for a pickup
    they are still due to make.
    """
    data = dict(entry.data)
    affected = [b for b in stranded if b.vehicle_id == entry.vehicle_id]
    if user.role == "instructor":
        mine = _instructor_ids(db, user)
        affected = [b for b in affected if b.instructor_id in mine]
        changes = []
        for change in data.get("changes", []):
            if change.get("instructor_id") not in mine:
                continue
            booking = db.get(Booking, change["booking_id"])
            pickup = (
                booking
                and booking.instructor_id in mine
                and booking.pickup_requested
                and booking.status in ("scheduled", "needs_reassignment")
            )
            changes.append(
                {k: v for k, v in change.items() if pickup or k != "learner_phone"}
            )
        if "changes" in data:
            data["changes"] = changes
    reporter = db.get(User, entry.author)
    return {
        **public(entry),
        "data": data,
        "reporter_name": reporter.name if reporter else None,
        "affected_bookings": [public(b) for b in affected],
    }


def _stranded(db) -> list[Booking]:
    return list(db.scalars(select(Booking).where(Booking.status == "needs_reassignment")))


@router.get("/incidents", operation_id="listIncidents")
def list_incidents(db: DbSession, user: Current):
    require(user.role in ("owner", "receptionist", "instructor"))
    incidents = sorted(
        db.scalars(select(Entry).where(Entry.kind == "incident")),
        key=lambda e: (entry_day(e), e.created_at, e.id),
        reverse=True,
    )
    stranded = _stranded(db)
    return {"items": [incident_view(db, user, e, stranded) for e in incidents]}


@router.get("/staff-alerts", operation_id="listStaffAlerts")
def staff_alerts(
    request: Request, db: DbSession, user: Current, background: BackgroundTasks
):
    require(user.role in ("owner", "receptionist", "instructor"))
    if user.role != "instructor":
        _queue_reminders(request, db, background)
    return {"items": alerts_for(db, user.id)}


@router.get("/notifications", operation_id="listNotifications")
def my_notifications(
    request: Request, db: DbSession, user: Current, background: BackgroundTasks
):
    if user.role in ("owner", "receptionist"):
        return {"items": list_notifications(db)}
    require(user.role == "learner" and user.learner_id)
    _queue_reminders(request, db, background)
    return {"items": list_notifications(db, learner_id=user.learner_id)}


@router.post("/notifications/{notification_id}/read", operation_id="markNotificationRead")
def read_notification(notification_id: str, db: DbSession, user: Current):
    return mark_notification_read(db, notification_id=notification_id, user=user)


def _require_telegram_worker(request: Request, agent_key: str) -> None:
    name = channel(request, agent_key)
    require(name == "telegram", 403, "FORBIDDEN", "Telegram worker credential required.")


def _queue_reminders(request: Request, db, background: BackgroundTasks) -> None:
    """Queue and email what is due. These requests stand in for a separate scheduler."""
    enqueue_due_notices(db)
    _email_later(request, background)


def _email_later(request: Request, background: BackgroundTasks) -> None:
    if email_configured(request.app.state.settings):
        # After the response, so a slow mail server never delays the caller.
        background.add_task(_email_reminders, request.app)


def _email_reminders(app) -> None:
    if app.state.session_factory is None:
        return
    with app.state.session_factory() as db:
        send_due_emails(db, app.state.settings)


@router.post("/agent/notifications/claim", operation_id="claimAgentNotifications")
def agent_claim_notifications(
    request: Request,
    db: DbSession,
    body: ClaimNotificationsRequest,
    background: BackgroundTasks,
    agent_key: AgentKey = "",
):
    _require_telegram_worker(request, agent_key)
    _queue_reminders(request, db, background)
    # The worker polls this often, so the learner logins are read in one go.
    learners = {u.id: u for u in db.scalars(select(User).where(User.role == "learner"))}
    recipients = {
        owner.learner_id: link.external
        for link in db.scalars(select(Link).where(Link.channel == "telegram"))
        if (owner := learners.get(link.user_id))
    }
    return {
        "items": claim_notifications(
            db,
            limit=body.limit,
            lease_seconds=body.lease_seconds,
            recipients=recipients,
        )
    }


@router.post(
    "/agent/notifications/{notification_id}/ack",
    operation_id="ackAgentNotification",
)
def agent_ack_notification(
    request: Request,
    notification_id: str,
    body: AckNotificationRequest,
    db: DbSession,
    agent_key: AgentKey = "",
):
    _require_telegram_worker(request, agent_key)
    return ack_notification(
        db,
        notification_id=notification_id,
        delivered=body.delivered,
    )


def _teaches_in(db, user, vehicle_id: str) -> bool:
    """Vehicles this instructor has a current, upcoming or same-day lesson in."""
    mine = _instructor_ids(db, user)
    today = now().astimezone(IST).date()
    return any(
        b.instructor_id in mine
        and (b.ends_at > now() or b.starts_at.astimezone(IST).date() == today)
        for b in db.scalars(
            select(Booking).where(
                Booking.vehicle_id == vehicle_id,
                Booking.status.in_(("scheduled", "in_progress", "needs_reassignment")),
            )
        )
    )


def _open_incidents(db, vehicle_id: str) -> list[Entry]:
    return [
        e
        for e in db.scalars(
            select(Entry).where(Entry.vehicle_id == vehicle_id, Entry.kind == "incident")
        )
        if e.data.get("status") == "open"
    ]


@router.post("/vehicles/{vehicle_id}/incidents")
def breakdown(
    vehicle_id: str,
    body: Incident,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
    key: OptionalKey = None,
):
    require(user.role in ("owner", "receptionist", "instructor"))
    require(
        body.occurred_at is None or body.occurred_at <= now(),
        422,
        "INVALID_DATE",
        "A breakdown cannot be in the future.",
    )

    def work():
        lock_vehicle_class(db, get(db, Vehicle, vehicle_id).vehicle_class)
        car = get(db, Vehicle, vehicle_id, True)
        # Checked here so a retried report is answered before its lessons have moved away.
        require(
            user.role != "instructor" or _teaches_in(db, user, car.id),
            403,
            "FORBIDDEN",
            "You can only report a vehicle you have a lesson in.",
        )
        require(
            car.status != "inactive",
            409,
            "VEHICLE_INACTIVE",
            f"{car.label} is inactive, so it has no lessons to move.",
        )
        require(
            not _open_incidents(db, car.id),
            409,
            "BREAKDOWN_OPEN",
            f"{car.label} is already reported off the road.",
        )
        car.status = "garage"
        incident = Entry(
            kind="incident",
            vehicle_id=car.id,
            author=user.id,
            data={
                "reason": body.reason,
                "status": "open",
                "occurred_at": (body.occurred_at or now()).isoformat(),
            },
        )
        db.add(incident)
        db.flush()
        changes = move_to_another_car(
            db,
            db.scalars(
                select(Booking)
                .where(
                    Booking.vehicle_id == car.id,
                    Booking.ends_at > now(),
                    Booking.status.in_(("scheduled", "in_progress", "needs_reassignment")),
                )
                .order_by(Booking.starts_at)
                .with_for_update()
            ),
            at=body.occurred_at,
        )
        incident.data = {**incident.data, "changes": changes}
        tell_staff(
            db,
            user,
            car,
            changes,
            dedupe=f"breakdown:{incident.id}",
            headline=f"{car.label} is off the road: {body.reason}. Reported by {user.name}.",
        )
        db.flush()
        return incident_view(db, user, incident, _stranded(db))

    if key:
        result = run_idempotent(
            db,
            actor_id=user.id,
            key=key,
            payload=["breakdown", vehicle_id, body.model_dump()],
            work=work,
        )
    else:
        result = work()
        db.commit()
    _email_later(request, background)
    return result


@router.post("/incidents/{incident_id}/resolve")
def resolve(incident_id: str, db: DbSession, user: Current):
    office(user)
    entry = get(db, Entry, incident_id, True)
    require(entry.kind == "incident")
    car = get(db, Vehicle, entry.vehicle_id, True)
    # One repair closes every report on the car, including older duplicates.
    for row in {entry.id: entry, **{e.id: e for e in _open_incidents(db, car.id)}}.values():
        row.data = {**row.data, "status": "resolved", "resolved_at": now().isoformat()}
    # A car retired while it was off the road stays retired.
    if car.status != "inactive":
        car.status = "available"
    db.commit()
    return public(car)


@router.get("/vehicles/{vehicle_id}/costs", operation_id="listVehicleCosts")
def list_vehicle_costs(
    vehicle_id: str,
    db: DbSession,
    user: Current,
    start: date | None = None,
    end: date | None = None,
):
    """Newest spend first, optionally limited to the days it was spent on."""
    require(user.role == "owner")
    require(not (start and end) or start <= end, 422, "INVALID_DATE", "Choose a valid period.")
    get(db, Vehicle, vehicle_id)
    rows = [
        row
        for row in db.scalars(
            select(Entry).where(Entry.kind == "costs", Entry.vehicle_id == vehicle_id)
        )
        if not row.data.get("voided_at")
        and (start is None or entry_day(row) >= start)
        and (end is None or entry_day(row) <= end)
    ]
    rows.sort(key=lambda row: (entry_day(row), row.created_at, row.id), reverse=True)
    total_paise = sum(int(row.data.get("amount_paise", 0)) for row in rows)
    return {"items": [public(row) for row in rows], "total_paise": total_paise}


@router.post("/vehicles/{vehicle_id}/costs/{cost_id}/void", operation_id="voidVehicleCost")
def void_vehicle_cost(vehicle_id: str, cost_id: str, db: DbSession, user: Current):
    """Take a wrong entry out of the totals. The row is kept."""
    require(user.role == "owner")
    entry = get(db, Entry, cost_id, True)
    require(
        entry.kind == "costs" and entry.vehicle_id == vehicle_id,
        404,
        "NOT_FOUND",
        "Cost not found.",
    )
    if not entry.data.get("voided_at"):
        entry.data = {**entry.data, "voided_at": now().isoformat(), "voided_by": user.id}
        db.commit()
    return public(entry)


@router.get("/vehicles/{vehicle_id}/fines", operation_id="listVehicleFines")
def list_vehicle_fines(vehicle_id: str, db: DbSession, user: Current):
    office(user)
    get(db, Vehicle, vehicle_id)
    rows = sorted(
        db.scalars(select(Entry).where(Entry.kind == "fines", Entry.vehicle_id == vehicle_id)),
        key=lambda row: (entry_day(row), row.created_at, row.id),
        reverse=True,
    )
    return {"items": [fine_view(db, row) for row in rows]}


@router.patch("/fines/{fine_id}", operation_id="updateFineAttribution")
def update_fine_attribution(
    fine_id: str,
    body: FineAttributionUpdate,
    db: DbSession,
    user: Current,
):
    office(user)
    entry = get(db, Entry, fine_id, True)
    require(entry.kind == "fines", 404, "NOT_FOUND", "Fine record not found.")
    updates = body.model_dump(exclude_unset=True)
    learner_id = updates.get("confirmed_learner_id")
    instructor_id = updates.get("confirmed_instructor_id")
    booking_id = updates.get("confirmed_booking_id")
    require(
        not (learner_id and instructor_id), 422, "INVALID_DRIVER", "Choose one driver, not two."
    )
    if learner_id:
        get(db, Learner, learner_id)
    if instructor_id:
        get(db, Instructor, instructor_id)
    if booking_id:
        booking = get(db, Booking, booking_id)
        raw = entry.data.get("occurred_at")
        matches = (
            drove(
                booking,
                entry.vehicle_id,
                datetime.fromisoformat(raw).astimezone(IST),
                swaps_by_booking(db),
            )
            if raw
            else booking.vehicle_id == entry.vehicle_id
        )
        require(
            matches,
            422,
            "BOOKING_MISMATCH",
            "That lesson was not in this vehicle at the time of the offence.",
        )
        require(
            (not learner_id or booking.learner_id == learner_id)
            and (not instructor_id or booking.instructor_id == instructor_id),
            422,
            "BOOKING_MISMATCH",
            "That driver was not on this lesson.",
        )

    data = {**entry.data, "status": body.status, "attribution_reviewed_by": user.id}
    if "note" in updates:
        # Kept apart from the offence description.
        data["review_note"] = updates["note"]
    if body.status == "unassigned":
        data.update(
            confirmed_learner_id=None, confirmed_instructor_id=None, confirmed_booking_id=None
        )
    elif learner_id or instructor_id:
        data.update(
            confirmed_learner_id=learner_id,
            confirmed_instructor_id=instructor_id,
            confirmed_booking_id=booking_id,
        )
    elif "confirmed_learner_id" in updates or "confirmed_instructor_id" in updates:
        # Sent empty on purpose: nobody is attributed.
        data.update(
            confirmed_learner_id=None, confirmed_instructor_id=None, confirmed_booking_id=None
        )
    elif booking_id:
        data["confirmed_booking_id"] = booking_id
    require(
        body.status != "confirmed"
        or data.get("confirmed_learner_id")
        or data.get("confirmed_instructor_id"),
        422,
        "DRIVER_REQUIRED",
        "Choose who was driving.",
    )
    entry.data = data
    entry.learner_id = data.get("confirmed_learner_id")
    entry.instructor_id = data.get("confirmed_instructor_id")
    db.commit()
    return fine_view(db, entry)


@router.post("/vehicles/{vehicle_id}/{category}", status_code=201)
def fleet_entry(
    vehicle_id: str,
    category: str,
    body: Event,
    db: DbSession,
    user: Current,
    key: OptionalKey = None,
):
    office(user)
    require(category in ("costs", "fines"))
    require(category != "costs" or user.role == "owner")

    require(
        category != "fines" or body.occurred_at,
        422,
        "OFFENCE_TIME",
        "Enter when the offence happened.",
    )
    require(
        category != "fines" or body.occurred_at <= now(),
        422,
        "INVALID_DATE",
        "An offence cannot be in the future.",
    )
    # By day, as a cost is recorded at noon.
    require(
        category != "costs"
        or body.occurred_at is None
        or body.occurred_at.astimezone(IST).date() <= now().astimezone(IST).date(),
        422,
        "INVALID_DATE",
        "A cost cannot be dated in the future.",
    )

    def work():
        get(db, Vehicle, vehicle_id)
        data = body.model_dump(mode="json")
        if category == "fines":
            del data["category"], data["odometer_km"]
            match = lesson_in_car(db, vehicle_id, body.occurred_at.astimezone(IST))
            data["possible_booking_id"] = match.id if match else None
            data["status"] = "unassigned"
        row = Entry(kind=category, vehicle_id=vehicle_id, author=user.id, data=data)
        db.add(row)
        db.flush()
        return public(row)

    if key:
        return run_idempotent(
            db,
            actor_id=user.id,
            key=key,
            payload=[category, vehicle_id, body.model_dump()],
            work=work,
        )
    result = work()
    db.commit()
    return result


@router.post("/instructors/{instructor_id}/absences")
def absence(
    instructor_id: str,
    date: date,
    request: Request,
    db: DbSession,
    user: Current,
    background: BackgroundTasks,
    until: date | None = None,
):
    """Leave from `date` to `until` inclusive; one day when `until` is left out."""
    office(user)
    get(db, Instructor, instructor_id, True)
    last = until or date
    require(
        date <= last <= date + timedelta(days=MAX_LEAVE_DAYS - 1),
        422,
        "INVALID_DATE",
        f"Leave runs forwards and covers at most {MAX_LEAVE_DAYS} days.",
    )
    days = {date + timedelta(days=n) for n in range((last - date).days + 1)}
    recorded = {
        entry.data.get("date")
        for entry in db.scalars(
            select(Entry).where(Entry.kind == "absence", Entry.instructor_id == instructor_id)
        )
    }
    for day in sorted(days):
        if str(day) not in recorded:
            db.add(
                Entry(
                    kind="absence",
                    instructor_id=instructor_id,
                    author=user.id,
                    data={"date": str(day)},
                )
            )
    db.flush()
    covered = cover_absence(
        db,
        (
            b
            for b in db.scalars(
                select(Booking)
                .where(
                    Booking.instructor_id == instructor_id,
                    Booking.status.in_(("scheduled", "in_progress")),
                )
                .order_by(Booking.starts_at)
                .with_for_update()
            )
            if b.starts_at.astimezone(IST).date() in days
        ),
    )
    db.commit()
    _email_later(request, background)
    return {"status": "recorded", **covered}


@router.get("/licences/expiring", operation_id="listExpiringLicences")
def list_expiring_licences(
    request: Request, db: DbSession, user: Current, background: BackgroundTasks
):
    office(user)
    # Opening the office dashboard is enough to remind learners, with no worker running.
    _queue_reminders(request, db, background)
    today = now().astimezone(IST).date()
    # Learners no reminder can reach: the office has to phone them.
    logins = {
        u.id: u.learner_id
        for u in db.scalars(select(User).where(User.role == "learner"))
        if u.active and u.learner_id
    }
    on_telegram = {
        logins.get(link.user_id)
        for link in db.scalars(select(Link).where(Link.channel == "telegram"))
    }
    emailed = set(logins.values()) if email_configured(request.app.state.settings) else set()
    items = []
    for entry in db.scalars(select(Entry).where(Entry.kind == "licence")):
        raw_expiry = entry.data.get("expires_on")
        if not raw_expiry:
            continue
        expires_on = date.fromisoformat(str(raw_expiry))
        level = expiry_alert_level(expires_on, today=today)
        if level is None:
            continue
        if entry.data.get("stage") == "passed":
            continue
        learner = db.get(Learner, entry.learner_id)
        items.append(
            {
                **public(entry),
                "learner_name": learner.name if learner else "Learner",
                "learner_phone": learner.phone if learner else None,
                "no_outreach": entry.learner_id not in emailed | on_telegram,
                "days_remaining": (expires_on - today).days,
                "alert_level": level,
            }
        )
    # Still in time first (soonest first), then expired (most recent first).
    items.sort(key=lambda row: (row["days_remaining"] < 0, abs(row["days_remaining"])))
    return {"items": items}


@router.get("/me/quiz-attempts", operation_id="listMyQuizAttempts")
def list_my_quiz_attempts(db: DbSession, user: Current):
    require(user.role == "learner" and user.learner_id)
    rows = sorted(
        db.scalars(
            select(Entry).where(
                Entry.kind == "quiz",
                Entry.learner_id == user.learner_id,
            )
        ),
        key=lambda row: row.created_at,
        reverse=True,
    )
    return {"items": [public(row) for row in rows]}


@router.post("/me/reviews", status_code=201, operation_id="createLearnerReview")
def create_learner_review(
    body: ReviewCreateRequest,
    db: DbSession,
    user: Current,
):
    require(user.role == "learner" and user.learner_id)
    passed = any(
        e.data.get("stage") == "passed"
        or e.data.get("result") == "passed"
        or any(past.get("stage") == "passed" for past in e.data.get("history", []))
        for kind in ("licence", "attempt")
        for e in db.scalars(
            select(Entry).where(Entry.kind == kind, Entry.learner_id == user.learner_id)
        )
    )
    require(passed, 409, "TEST_STATUS", "You can leave a review once you have passed your test.")
    entry = Entry(
        kind="review",
        learner_id=user.learner_id,
        author=user.id,
        data=body.model_dump(),
    )
    db.add(entry)
    db.commit()
    return public(entry)


@router.get("/reports/instructor-pay", operation_id="getInstructorPayReport")
def get_instructor_pay_report(
    db: DbSession,
    user: Current,
    start: date | None = None,
    end: date | None = None,
    hourly_rate_paise: int = Query(default=30_000, gt=0, le=500_000),
):
    require(user.role == "owner")
    today = now().astimezone(IST).date()
    period_start = start or today.replace(day=1)
    period_end = end or today
    return instructor_pay_report(
        db,
        start=period_start,
        end=period_end,
        hourly_rate_paise=hourly_rate_paise,
    )


@router.get("/bookings/{booking_id}/slots", operation_id="listReplacementSlots")
def replacement_slots(
    booking_id: str,
    date: date,
    db: DbSession,
    user: Current,
    preference: str | None = None,
    instructor_id: str | None = None,
):
    row = db.scalar(roster(db, user).where(Booking.id == booking_id))
    require(row, 404, "NOT_FOUND", "Booking not found.")
    car_id = None
    if row.kind == "test":
        case, car_id = driving_test_rules(db, row)
        require_test_date(case, date)
    gender = instructor_gender(db, row.learner_id, preference)
    found = {
        "slots": search_availability(
            db,
            learner_id=row.learner_id,
            course=course_for_booking(db, row),
            day=date,
            ignore_booking_id=row.id,
            gender_preference=gender,
            instructor_id=instructor_id,
            practice_car_id=car_id,
        ),
        "woman_only": gender == "female",
    }
    if car_id:
        found["practice_vehicle"] = get(db, Vehicle, car_id).label
    return found


@router.get("/enquiries/{enquiry_id}/slots", operation_id="listTrialSlots")
def trial_slots(
    enquiry_id: str,
    date: date,
    db: DbSession,
    user: Current,
    preference: str | None = None,
):
    office(user)
    enquiry = get(db, Enquiry, enquiry_id)
    require(
        enquiry.stage not in ("converted", "lost"),
        409,
        "INVALID_STAGE",
        "Only active enquiries can book a trial.",
    )
    gender = instructor_gender(db, enquiry.learner_id, preference)
    return {
        "slots": search_availability(
            db,
            learner_id=enquiry.learner_id,
            course=get(db, Course, enquiry.course_id),
            day=date,
            gender_preference=gender,
        ),
        "woman_only": gender == "female",
    }


@router.get("/fleet/summary", operation_id="getFleetSummary")
def fleet_summary(db: DbSession, user: Current):
    """Papers due, breakdown frequency and running cost for every vehicle."""
    require(user.role in ("owner", "receptionist", "instructor"))
    today = now().astimezone(IST).date()
    entries = list(
        db.scalars(select(Entry).where(Entry.kind.in_(("incident", "costs", "fines"))))
    )
    papers = all_papers(db)
    items = []
    for car in sorted(db.scalars(select(Vehicle)), key=lambda v: (len(v.label), v.label)):
        mine = [e for e in entries if e.vehicle_id == car.id]
        incidents = [e for e in mine if e.kind == "incident"]
        # The last 90 IST calendar days, today included.
        recent = sum(0 <= (today - entry_day(e)).days < 90 for e in incidents)
        item = {
            **public(car),
            "due": [
                {"what": what, "date": str(due), "days": (due - today).days}
                for what, due in due_dates(car, papers.get(car.id, {}))
                if (due - today).days <= 30
            ],
            "breakdowns": len(incidents),
            "breakdowns_90d": recent,
            "repeat_breakdowns": recent >= REPEAT_BREAKDOWNS,
            "open_incident_id": next(
                (e.id for e in incidents if e.data.get("status") == "open"), None
            ),
        }
        if user.role == "instructor":
            item["can_report"] = _teaches_in(db, user, car.id)
        else:
            item["papers"] = papers.get(car.id, {})
            item["unassigned_fines"] = sum(
                e.kind == "fines" and fine_status(e) == "unassigned" for e in mine
            )
        if user.role == "owner":
            item["cost_paise"] = sum(
                int(e.data.get("amount_paise", 0))
                for e in mine
                if e.kind == "costs" and not e.data.get("voided_at")
            )
        items.append(item)
    return {"items": items}


@router.get("/reviews", operation_id="listReviews")
def list_reviews(db: DbSession, user: Current):
    office(user)
    rows = db.scalars(
        select(Entry).where(Entry.kind == "review").order_by(Entry.created_at.desc())
    )
    return {
        "items": [
            {**public(e), "learner_name": get(db, Learner, e.learner_id).name} for e in rows
        ]
    }
