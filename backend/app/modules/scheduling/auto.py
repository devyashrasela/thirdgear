"""Books lessons for learners who opted in: settings, runs and the weekly clock."""

import asyncio
import logging
from collections import Counter
from contextlib import nullcontext
from datetime import date, datetime, time, timedelta

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Booking,
    Course,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Notice,
    User,
    Vehicle,
    now,
)
from app.modules.notifications.email import email_configured, send_due_emails
from app.modules.notifications.staff import office_ids, tell
from app.modules.scheduling import grace
from app.modules.scheduling.planner import (
    Planned,
    Planner,
    Request,
    Stranded,
    minutes,
    week_of,
)
from app.modules.scheduling.preferences import KIND as PREFERENCE
from app.modules.scheduling.preferences import get_preferences
from app.modules.scheduling.rules import (
    ACTIVE_BOOKING_STATUSES,
    IST,
    OCCUPYING_BOOKING_STATUSES,
    TimeInterval,
)
from app.modules.scheduling.service import (
    EXCLUSION_SQLSTATE,
    _load_absences_by_instructor,
    _load_vehicle_blocks,
    _to_instructor_candidate,
    _to_vehicle_candidate,
    course_for_booking,
    credit_summary,
)
from app.security import get

logger = logging.getLogger(__name__)

SETTINGS_KIND = "schedule_settings"
RUN_KIND = "schedule_run"
# A server that was asleep still does the week's run, but not one that is days stale.
CATCH_UP = timedelta(hours=48)
TICK_SECONDS = 60
COUNTED = ACTIVE_BOOKING_STATUSES | {"complete", "late_cancelled"}


class SchedulerSettings(BaseModel):
    weekly_enabled: bool = True
    # Monday is 0.
    weekday: int = Field(default=6, ge=0, le=6)
    run_at: str = Field(default="18:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    horizon_days: int = Field(default=7, ge=1, le=28)
    working_days: list[int] = Field(default=[0, 1, 2, 3, 4, 5], min_length=1, max_length=7)
    book_new_learners: bool = True
    # Before a lesson with a pickup, for the instructor to reach the learner.
    travel_minutes: int = Field(default=15, ge=0, le=60)
    max_daily_lessons: int = Field(default=8, ge=1, le=20)

    @field_validator("working_days")
    @classmethod
    def known_days(cls, value: list[int]) -> list[int]:
        if any(day not in range(7) for day in value):
            raise ValueError("Days run from 0 (Monday) to 6 (Sunday).")
        return sorted(set(value))


def get_scheduler_settings(db: Session) -> SchedulerSettings:
    entry = db.scalar(select(Entry).where(Entry.kind == SETTINGS_KIND))
    return SchedulerSettings(**entry.data) if entry else SchedulerSettings()


def save_scheduler_settings(db: Session, value: SchedulerSettings, *, author: str) -> None:
    _lock(db)
    entry = db.scalar(select(Entry).where(Entry.kind == SETTINGS_KIND))
    if entry:
        entry.data, entry.author = value.model_dump(), author
    else:
        db.add(Entry(kind=SETTINGS_KIND, author=author, data=value.model_dump()))
    db.flush()


def _lock(db: Session) -> None:
    """One run at a time, held until the caller commits."""
    bind = getattr(db, "bind", None)
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("select pg_advisory_xact_lock(hashtextextended('auto-schedule',0))"))


def _requests(
    db: Session, *, days: list[date], today: date, learner_id: str | None, lock: bool
) -> tuple[list[Request], list[dict[str, str]]]:
    """One request per opted-in learner, for their oldest course with lessons left.

    Also returns enrolled learners with lessons left whom the scheduler cannot book.
    """
    wishes = {
        e.learner_id: e.data for e in db.scalars(select(Entry).where(Entry.kind == PREFERENCE))
    }
    enrollments = [
        e for e in db.scalars(select(Enrollment)) if learner_id in (None, e.learner_id)
    ]
    if lock:
        # The same lock a manual booking takes, so credits cannot be spent twice.
        for row in sorted(enrollments, key=lambda e: e.id):
            if wishes.get(row.learner_id, {}).get("auto_schedule"):
                get(db, Enrollment, row.id, lock=True)
    learners = {e.learner_id for e in enrollments}
    mine: dict[str, list[Booking]] = {}
    for booking in db.scalars(select(Booking).where(Booking.learner_id.in_(learners))):
        mine.setdefault(booking.learner_id, []).append(booking)
    courses = {c.id: c for c in db.scalars(select(Course))}

    requests: dict[str, Request] = {}
    not_set_up: dict[str, dict[str, str]] = {}
    for enrollment in sorted(enrollments, key=lambda e: (e.created_at, e.id)):
        learner = enrollment.learner_id
        if learner in requests or learner in not_set_up:
            continue
        history = mine.get(learner, [])
        used = sum(
            1
            for b in history
            if b.enrollment_id == enrollment.id and b.kind == "lesson" and b.status in COUNTED
        )
        if enrollment.credits - used <= 0:
            continue
        wish = wishes.get(learner)
        if not (wish and wish.get("auto_schedule")):
            not_set_up[learner] = {
                "learner_id": learner,
                "reason": "Automatic booking is off." if wish else "No lesson times saved.",
            }
            continue
        course = courses[enrollment.course_id]
        kept = [b for b in history if b.status in OCCUPYING_BOOKING_STATUSES]
        usual = max(
            (b for b in kept if b.kind != "test"), key=lambda b: b.starts_at, default=None
        )
        began = usual.starts_at.astimezone(IST) if usual else None
        tests = [
            b.starts_at.astimezone(IST).date()
            for b in kept
            if b.kind == "test" and b.starts_at.astimezone(IST).date() >= today
        ]
        requests[learner] = Request(
            learner_id=learner,
            enrollment_id=enrollment.id,
            lesson_minutes=course.lesson_minutes,
            vehicle_class=course.vehicle_class,
            weekdays=frozenset(wish["days"]),
            time_from=minutes(wish["time_from"]),
            time_to=minutes(wish["time_to"]),
            per_week=wish["lessons_per_week"],
            woman_only=wish.get("woman_instructor", False),
            remaining=enrollment.credits - used,
            taken_days={b.starts_at.astimezone(IST).date() for b in history},
            week_counts=Counter(
                week_of(b.starts_at.astimezone(IST).date())
                for b in history
                if b.kind in ("lesson", "extra") and b.status in COUNTED
            ),
            pickup=wish.get("pickup", False),
            test_on=min(tests, default=None),
            waiting_since=(began or enrollment.created_at.astimezone(IST)).date(),
            usual_instructor=usual.instructor_id if usual else None,
            usual_vehicle=usual.vehicle_id if usual else None,
            usual_start=began.hour * 60 + began.minute if began else None,
        )
    return list(requests.values()), list(not_set_up.values())


def _stranded(db: Session, *, current: datetime, last: date, lock: bool) -> list[Booking]:
    """Lessons waiting for a car or instructor. Driving tests are left to reception."""
    query = select(Booking).where(
        Booking.status == "needs_reassignment", Booking.starts_at > current
    )
    if lock:
        query = query.with_for_update()
    return [
        b
        for b in db.scalars(query)
        if b.kind != "test" and b.starts_at.astimezone(IST).date() <= last
    ]


def _booking(lesson: Planned) -> Booking:
    return Booking(
        learner_id=lesson.learner_id,
        enrollment_id=lesson.enrollment_id,
        instructor_id=lesson.instructor_id,
        vehicle_id=lesson.vehicle_id,
        starts_at=lesson.starts_at,
        ends_at=lesson.ends_at,
        kind="lesson",
        status="scheduled",
        version=1,
        pickup_requested=lesson.pickup,
    )


def _insert(db: Session, lessons: list[Planned]) -> list[Booking]:
    """Write in one batch. If someone took a slot meanwhile, keep all the others."""
    savepoint = getattr(db, "begin_nested", nullcontext)

    def write(batch: list[Planned]) -> list[Booking]:
        with savepoint():
            rows = [_booking(lesson) for lesson in batch]
            for row in rows:
                db.add(row)
            db.flush()
        return rows

    def taken(exc: IntegrityError) -> bool:
        return getattr(exc.orig, "sqlstate", "") == EXCLUSION_SQLSTATE

    try:
        return write(lessons) if lessons else []
    except IntegrityError as exc:
        if not taken(exc):
            raise
    written = []
    for lesson in lessons:
        try:
            written += write([lesson])
        except IntegrityError as exc:
            if not taken(exc):
                raise
    return written


def _repair(db: Session, row: Booking, lesson: Planned) -> bool:
    """Give a stranded booking its new time, instructor and car."""
    savepoint = getattr(db, "begin_nested", nullcontext)
    try:
        with savepoint():
            row.starts_at, row.ends_at = lesson.starts_at, lesson.ends_at
            row.instructor_id, row.vehicle_id = lesson.instructor_id, lesson.vehicle_id
            row.status = "scheduled"
            row.version += 1
            db.flush()
        return True
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", "") != EXCLUSION_SQLSTATE:
            raise
        db.refresh(row)
        return False


def _when(value: datetime) -> str:
    return f"{value.astimezone(IST):%a %d %b %H:%M}"


def _tell(
    db: Session,
    run_id: str,
    rows: list[Booking],
    repaired: list[Booking],
    teachers: dict[str, Instructor],
    vehicles: dict[str, Vehicle],
) -> None:
    """One summary per learner and per instructor, not one message per lesson."""
    by_learner: dict[str, list[Booking]] = {}
    by_teacher: dict[str, list[Booking]] = {}
    for row in sorted(rows, key=lambda r: r.starts_at):
        by_learner.setdefault(row.learner_id, []).append(row)
    for row in sorted([*rows, *repaired], key=lambda r: r.starts_at):
        by_teacher.setdefault(row.instructor_id, []).append(row)
    for learner_id, mine in by_learner.items():
        times = ", ".join(f"{_when(r.starts_at)} with {teachers[r.instructor_id].name}" for r in mine)
        db.add(
            Notice(
                learner_id=learner_id,
                # The prefix is what gets this emailed as well as sent on Telegram.
                dedupe=f"schedule:{run_id}:{learner_id}",
                message=f"We booked {len(mine)} driving lesson(s) for you (IST): {times}. "
                "You can cancel or move them free of charge for 24 hours.",
                status="pending",
            )
        )
    for row in repaired:
        db.add(
            Notice(
                learner_id=row.learner_id,
                dedupe=f"{row.id}:{row.version}:{row.status}",
                message=f"Your lesson is arranged: {_when(row.starts_at)} IST with "
                f"{teachers[row.instructor_id].name} in {vehicles[row.vehicle_id].label}.",
                status="pending",
            )
        )
    for instructor_id, mine in by_teacher.items():
        times = ", ".join(f"{_when(r.starts_at)} in {vehicles[r.vehicle_id].label}" for r in mine)
        tell(
            db,
            teachers[instructor_id].user_id,
            dedupe=f"schedule:{run_id}",
            message=f"{len(mine)} lesson(s) added to your diary (IST): {times}.",
        )


def run_schedule(
    db: Session,
    *,
    trigger: str,
    author: str,
    learner_id: str | None = None,
    preview: bool = False,
    clock_now: datetime | None = None,
) -> dict[str, object]:
    """Repair stranded lessons, then fill the coming days.

    A preview writes nothing. The caller commits.
    """
    if not preview:
        _lock(db)
    current = clock_now or now()
    settings = get_scheduler_settings(db)
    today = current.astimezone(IST).date()
    last = today + timedelta(days=settings.horizon_days)
    days = [
        day
        for day in (today + timedelta(days=n) for n in range(1, settings.horizon_days + 1))
        if day.weekday() in settings.working_days
    ]
    requests, not_set_up = _requests(
        db, days=days, today=today, learner_id=learner_id, lock=not preview
    )
    # One learner's enrolment is no reason to touch everyone else's lessons.
    stranded = (
        [] if learner_id else _stranded(db, current=current, last=last, lock=not preview)
    )
    waiting = {b.id: b for b in stranded}
    teachers = {r.id: r for r in db.scalars(select(Instructor))}
    absences = _load_absences_by_instructor(db)
    vehicles = {v.id: v for v in db.scalars(select(Vehicle))}
    women_asked_for = {
        e.learner_id
        for e in db.scalars(select(Entry).where(Entry.kind == PREFERENCE))
        if e.data.get("woman_instructor")
    }
    result = Planner(
        days=days,
        today=today,
        instructors=[
            _to_instructor_candidate(r, absences.get(r.id, frozenset())) for r in teachers.values()
        ],
        vehicles=[_to_vehicle_candidate(v) for v in vehicles.values()],
        booked=[
            (
                b.learner_id,
                b.instructor_id,
                b.vehicle_id,
                TimeInterval(b.starts_at, b.ends_at),
                b.pickup_requested,
            )
            for b in db.scalars(select(Booking).where(Booking.ends_at > current))
            if b.status in OCCUPYING_BOOKING_STATUSES and b.id not in waiting
        ],
        blocked=_load_vehicle_blocks(db),
        now=current,
        travel=settings.travel_minutes,
        max_daily=settings.max_daily_lessons,
    ).run(
        requests,
        [
            Stranded(
                booking_id=b.id,
                learner_id=b.learner_id,
                instructor_id=b.instructor_id,
                vehicle_id=b.vehicle_id,
                interval=TimeInterval(b.starts_at, b.ends_at),
                vehicle_class=course_for_booking(db, b).vehicle_class,
                # As in replacement_instructor: a woman is only replaced by a woman.
                woman_only=b.learner_id in women_asked_for
                or teachers[b.instructor_id].gender == "female",
                pickup=b.pickup_requested,
            )
            for b in stranded
        ],
    )
    names = {row.id: row.name for row in db.scalars(select(Learner))}

    def view(lesson: Planned | Booking) -> dict[str, object]:
        return {
            "learner_id": lesson.learner_id,
            "learner_name": names.get(lesson.learner_id, "Learner"),
            "instructor_id": lesson.instructor_id,
            "instructor_name": teachers[lesson.instructor_id].name,
            "vehicle_label": vehicles[lesson.vehicle_id].label,
            "starts_at": lesson.starts_at.isoformat(),
            "ends_at": lesson.ends_at.isoformat(),
        }

    repairs = []
    left = list(result.unrepaired)
    fixed: list[Booking] = []
    for booking_id, lesson in result.repaired.items():
        row = waiting[booking_id]
        was = row.starts_at
        if not preview and not _repair(db, row, lesson):
            left.append(booking_id)
            continue
        repairs.append({**view(lesson), "was": was.isoformat()})
        fixed.append(row)
        if not preview and lesson.starts_at != was:
            grace.mark(db, row, author=author, at=current)
    rows = result.lessons if preview else _insert(db, result.lessons)

    report: dict[str, object] = {
        "trigger": trigger,
        "preview": preview,
        "booked": len(rows),
        "lessons": [view(r) for r in sorted(rows, key=lambda r: r.starts_at)],
        "repaired": repairs,
        "not_repaired": [view(waiting[i]) for i in left],
        "unplaced": [
            {
                "learner_id": m.learner_id,
                "learner_name": names.get(m.learner_id, "Learner"),
                "missing": m.missing,
                "reason": m.reason,
                "suggestion": view(m.suggestion) if m.suggestion else None,
            }
            for m in result.unplaced
        ],
        "not_set_up": [
            {**item, "learner_name": names.get(item["learner_id"], "Learner")}
            for item in not_set_up
        ],
        "unreachable": [],
    }
    if preview:
        return report

    reachable = {u.learner_id for u in db.scalars(select(User)) if u.active and u.role == "learner"}
    report["unreachable"] = sorted(
        {names.get(r.learner_id, "Learner") for r in [*rows, *fixed] if r.learner_id not in reachable}
    )
    # A new learner with nothing to book leaves no trace; office and weekly runs always do.
    if rows or result.unplaced or trigger != "new_learner":
        record = Entry(kind=RUN_KIND, author=author, data=report)
        db.add(record)
        db.flush()
        for row in rows:
            grace.mark(db, row, author=author, at=current)
        _tell(db, record.id, rows, fixed, teachers, vehicles)
        if trigger != "manual":
            for user_id in office_ids(db):
                tell(
                    db,
                    user_id,
                    dedupe=f"schedule:{record.id}",
                    message=f"Automatic scheduling booked {len(rows)} lesson(s) and repaired "
                    f"{len(fixed)}. {len(result.unplaced)} learner(s) and {len(left)} "
                    "lesson(s) need your attention on the Schedule page.",
                )
    db.flush()
    return report


def recent_runs(db: Session, limit: int = 5) -> list[dict[str, object]]:
    rows = sorted(
        db.scalars(select(Entry).where(Entry.kind == RUN_KIND)),
        key=lambda e: e.created_at,
        reverse=True,
    )
    return [{**e.data, "id": e.id, "created_at": e.created_at} for e in rows[:limit]]


def last_due(settings: SchedulerSettings, current: datetime) -> datetime:
    """The most recent moment the weekly run should have happened."""
    local = current.astimezone(IST)
    day = local.date() - timedelta(days=(local.weekday() - settings.weekday) % 7)
    due = datetime.combine(day, time.fromisoformat(settings.run_at), IST)
    return due if due <= local else due - timedelta(days=7)


def run_if_due(db: Session, *, clock_now: datetime | None = None) -> dict[str, object] | None:
    current = clock_now or now()
    settings = get_scheduler_settings(db)
    due = last_due(settings, current)
    if not settings.weekly_enabled or current - due > CATCH_UP:
        return None
    # Locked before looking, so two server processes cannot both run it.
    _lock(db)
    done = any(
        e.data["trigger"] == "weekly" and e.created_at >= due
        for e in db.scalars(select(Entry).where(Entry.kind == RUN_KIND))
    )
    if done:
        return None
    report = run_schedule(db, trigger="weekly", author="system", clock_now=current)
    db.commit()
    return report


def _in_session(app, work) -> None:
    """Background work in its own session. A failure is logged, never raised."""
    factory = getattr(app.state, "session_factory", None)
    if factory is None:
        return
    try:
        with factory() as db:
            work(db)
            if email_configured(app.state.settings):
                send_due_emails(db, app.state.settings)
    except Exception:
        logger.exception("Automatic scheduling failed")


def _credits_left(db: Session, learner_id: str) -> bool:
    rows = list(db.scalars(select(Enrollment).where(Enrollment.learner_id == learner_id)))
    return any(credit_summary(db, row)["remaining_unreserved"] > 0 for row in rows)


def book_learner(db: Session, learner_id: str) -> dict[str, object]:
    """Book one learner's coming lessons now, and say what happened or what is missing.

    Called after an enrolment or saved lesson times has been committed, so a failure
    here never loses that change. Commits its own work.
    """
    result: dict[str, object] = {
        "status": "failed",
        "booked": 0,
        "lessons": [],
        "missing": 0,
        "reason": None,
        "suggestion": None,
        "closed_days": [],
    }
    try:
        settings = get_scheduler_settings(db)
        wish = get_preferences(db, learner_id)
        if not _credits_left(db, learner_id):
            return {**result, "status": "no_lessons_left"}
        if not wish:
            return {**result, "status": "no_times"}
        if not wish.get("auto_schedule"):
            return {**result, "status": "opted_out"}
        if not settings.book_new_learners:
            return {**result, "status": "switched_off"}
        closed = [day for day in wish["days"] if day not in settings.working_days]
        result["closed_days"] = closed
        if len(closed) == len(wish["days"]):
            return {**result, "status": "closed_days"}
        report = run_schedule(db, trigger="new_learner", author="system", learner_id=learner_id)
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Booking a learner's lessons failed")
        return result
    short = next(iter(report["unplaced"]), None)
    if short:
        result.update({key: short[key] for key in ("missing", "reason", "suggestion")})
    status = "booked" if report["booked"] else "full" if short else "up_to_date"
    return {**result, "status": status, "booked": report["booked"], "lessons": report["lessons"]}


def email_queued(app) -> None:
    """Send what a booking queued. For after the response, as mail servers are slow."""
    _in_session(app, lambda db: None)


async def weekly_clock(app) -> None:
    while True:
        await asyncio.sleep(TICK_SECONDS)
        await asyncio.to_thread(_in_session, app, run_if_due)
