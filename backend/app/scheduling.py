import hashlib
import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.models import (
    Action,
    Booking,
    Course,
    Enrollment,
    Entry,
    Instructor,
    Notice,
    Vehicle,
    now,
    public,
)
from app.modules.scheduling import grace
from app.modules.scheduling.service import instructor_away
from app.security import get, require

IST = ZoneInfo("Asia/Kolkata")
ACTIVE = ("scheduled", "needs_reassignment")


def once(db, actor, key, payload, work):
    require(
        key and len(key) <= 150,
        422,
        "ACTION_KEY_REQUIRED",
        "Supply an Idempotency-Key.",
    )
    scope = f"{actor}:{key}"
    digest = hashlib.sha256(
        json.dumps(jsonable_encoder(payload), sort_keys=True).encode()
    ).hexdigest()
    db.execute(
        text("select pg_advisory_xact_lock(hashtextextended(:scope,0))"),
        {"scope": scope},
    )
    previous = db.scalar(select(Action).where(Action.scope == scope))
    if previous:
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
        db.rollback()
        if getattr(exc.orig, "sqlstate", "") == "23P01":
            raise AppError(
                409, "SLOT_UNAVAILABLE", "That slot was just taken."
            ) from None
        raise AppError(
            409,
            "CONFLICT",
            "That clashes with an existing record. Refresh and try again.",
        ) from None


def credits(db, en):
    used = db.scalar(
        select(func.count())
        .select_from(Booking)
        .where(
            Booking.enrollment_id == en.id,
            Booking.kind == "lesson",
            Booking.status.in_((*ACTIVE, "complete", "late_cancelled")),
        )
    )
    return en.credits - used


def lesson_context(db, user, enrollment_id, lock=False):
    en = get(db, Enrollment, enrollment_id, lock)
    require(
        user.role in ("owner", "receptionist")
        or (user.role == "learner" and user.learner_id == en.learner_id)
    )
    return en, get(db, Course, en.course_id)


def fits(teacher, vehicle, course, start, end, blocks):
    a, b = start.astimezone(IST), end.astimezone(IST)
    return (
        a.date() == b.date()
        and time(6) <= a.time() < b.time() <= time(20)
        and vehicle.status == "available"
        and vehicle.vehicle_class == course.vehicle_class
        and teacher.qualification in ("both", course.vehicle_class)
        and any(
            lo <= a.strftime("%H:%M") and b.strftime("%H:%M") <= hi
            for lo, hi in teacher.shifts
        )
        and not any(
            x.instructor_id == teacher.id and x.data["date"] == str(a.date())
            for x in blocks
        )
    )


def available(
    db, en, course, day, earliest=time(6), latest=time(20), gender=None, ignore=None
):
    instructors = db.scalars(select(Instructor).order_by(Instructor.name)).all()
    cars = db.scalars(
        select(Vehicle)
        .where(
            Vehicle.status == "available", Vehicle.vehicle_class == course.vehicle_class
        )
        .order_by(Vehicle.label)
    ).all()
    blocks = db.scalars(select(Entry).where(Entry.kind == "absence")).all()
    start = datetime.combine(day, earliest, IST)
    limit = datetime.combine(day, latest, IST)
    query = select(Booking).where(
        Booking.status.in_(ACTIVE), Booking.starts_at < limit, Booking.ends_at > start
    )
    if ignore:
        query = query.where(Booking.id != ignore)
    occupied = db.scalars(query).all()
    result = []
    while (
        start + timedelta(minutes=course.lesson_minutes) <= limit and len(result) < 60
    ):
        end = start + timedelta(minutes=course.lesson_minutes)
        busy = [row for row in occupied if row.starts_at < end and row.ends_at > start]
        if start > now() and not any(b.learner_id == en.learner_id for b in busy):
            for teacher in instructors:
                if gender and teacher.gender != gender:
                    continue
                for car in cars:
                    if fits(teacher, car, course, start, end, blocks) and not any(
                        b.vehicle_id == car.id or b.instructor_id == teacher.id
                        for b in busy
                    ):
                        result.append(
                            dict(
                                slot_id=f"{int(start.timestamp())}.{teacher.id}.{car.id}",
                                starts_at=start,
                                ends_at=end,
                                instructor_name=teacher.name,
                                vehicle_label=car.label,
                            )
                        )
                        break
                else:
                    continue
                break
        start += timedelta(minutes=15)
    return result


def assign(db, row, course, slot):
    try:
        stamp, instructor_id, vehicle_id = slot.split(".")
        start = datetime.fromtimestamp(int(stamp), IST)
    except (ValueError, OverflowError, AttributeError, OSError):
        raise AppError(422, "INVALID_SLOT", "Select a current slot.") from None
    teacher = get(db, Instructor, instructor_id, True)
    vehicle = get(db, Vehicle, vehicle_id, True)
    end = start + timedelta(minutes=course.lesson_minutes)
    blocks = db.scalars(
        select(Entry).where(Entry.kind == "absence", Entry.instructor_id == teacher.id)
    ).all()
    require(
        start > now() and fits(teacher, vehicle, course, start, end, blocks),
        409,
        "SLOT_UNAVAILABLE",
        "That slot is unavailable.",
    )
    row.starts_at, row.ends_at, row.instructor_id, row.vehicle_id = (
        start,
        end,
        teacher.id,
        vehicle.id,
    )
    row.status = "scheduled"
    db.add(row)
    db.flush()
    return row


def notify(db, row, message):
    db.add(
        Notice(
            learner_id=row.learner_id,
            dedupe=f"{row.id}:{row.version}:{row.status}",
            message=message,
        )
    )


def describe(db, row, viewer=None):
    from app.models import Learner

    learner = get(db, Learner, row.learner_id)
    pickup = {}
    # roster() already limits instructors to their own lessons.
    if (
        viewer is not None
        and viewer.role == "instructor"
        and row.pickup_requested
        and row.status in ACTIVE
    ):
        pickup = {"pickup_address": learner.pickup, "learner_phone": learner.phone}
    if row.status == "needs_reassignment":
        # Lets the learner screen say whether it is the car or the person being arranged.
        pickup["reassignment_reason"] = (
            "instructor" if instructor_away(db, row) else "vehicle"
        )
    return {
        **pickup,
        **public(row),
        "vehicle_label": get(db, Vehicle, row.vehicle_id).label,
        "learner_name": learner.name,
        "instructor_name": get(db, Instructor, row.instructor_id).name,
        "credit_cost": grace.credit_cost(db, row, at=now()),
    }


def roster(db, user):
    stmt = select(Booking)
    if user.role == "learner":
        stmt = stmt.where(Booking.learner_id == user.learner_id)
    elif user.role == "instructor":
        stmt = stmt.join(Instructor).where(Instructor.user_id == user.id)
    else:
        require(user.role in ("owner", "receptionist"))
    return stmt.order_by(Booking.starts_at)
