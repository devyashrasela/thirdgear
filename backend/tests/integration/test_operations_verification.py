"""B08 operational verification scenarios.

Covers:
1. Car 7 breakdown -> stranded booking -> reassignment to Car 2 -> vehicle recovery
2. Instructor sickness -> disruption -> zero-credit cancellation inside 3h window
3. Failed move preserves original booking + exact 180-minute cancellation boundary
4. Two independent PostgreSQL sessions racing for one slot & partial overlap
   (runs when TEST_DATABASE_URL is configured; safely skipped otherwise).
"""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import AppError
from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Action,
    Booking,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Notice,
    Revoked,
    User,
    Vehicle,
)
from app.modules.scheduling.rules import IST
from app.modules.scheduling.service import (
    cancel_booking_tx,
    create_booking_tx,
    credit_summary,
    move_booking_tx,
)
from app.routers.operations import move_to_another_car
from app.security import issue, passwords


class InMemorySession:
    """In-memory session double for non-DB B08 verification scenarios."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
            Enrollment: {},
            Instructor: {},
            Vehicle: {},
            Booking: {},
            Entry: {},
            Notice: {},
            Action: {},
            Revoked: {},
        }
        self.pending: list[object] = []

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", str(uuid4()))
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", datetime.now(IST))
        if isinstance(obj, User) and obj.active is None:
            obj.active = True
        if isinstance(obj, Vehicle) and obj.status is None:
            obj.status = "available"
        if isinstance(obj, Instructor):
            if obj.qualification is None:
                obj.qualification = "both"
            if obj.gender is None:
                obj.gender = "unspecified"
            if obj.shifts is None:
                obj.shifts = [["06:00", "20:00"]]
        if isinstance(obj, Booking):
            if obj.status is None:
                obj.status = "scheduled"
            if obj.version is None:
                obj.version = 1
        self.pending.append(obj)

    def flush(self) -> None:
        for obj in self.pending:
            self.tables.setdefault(type(obj), {})[getattr(obj, "id")] = obj
        self.pending.clear()

    def commit(self) -> None:
        self.flush()

    def rollback(self) -> None:
        self.pending.clear()

    def get(self, model: type, identifier: str, **_kwargs: object) -> object | None:
        self.flush()
        return self.tables.get(model, {}).get(identifier)

    def _match(self, stmt: object) -> list[object]:
        self.flush()
        model = stmt.column_descriptions[0]["entity"]
        rows = list(self.tables.get(model, {}).values())
        for criterion in getattr(stmt, "_where_criteria", ()):
            op_name = getattr(criterion.operator, "__name__", "")
            col_name = criterion.left.name
            val = criterion.right.value
            if op_name == "in_op":
                rows = [r for r in rows if getattr(r, col_name) in val]
            elif op_name == "gt":
                rows = [r for r in rows if getattr(r, col_name) > val]
            elif op_name == "le":
                rows = [r for r in rows if getattr(r, col_name) <= val]
            else:
                rows = [r for r in rows if getattr(r, col_name) == val]
        return rows

    def scalar(self, stmt: object) -> object | None:
        rows = self._match(stmt)
        return rows[0] if rows else None

    def scalars(self, stmt: object) -> list[object]:
        return self._match(stmt)


def slot_id_for(dt: datetime, inst_id: str, veh_id: str) -> str:
    return f"{int(dt.astimezone(timezone.utc).timestamp())}.{inst_id}.{veh_id}"


def make_app_and_client(db: InMemorySession):
    settings = Settings(
        database_url=None,
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    return app, TestClient(app)


def auth_headers(app, user: User) -> dict[str, str]:
    class _Req:
        def __init__(self, target_app):
            self.app = target_app

    return {"Authorization": f"Bearer {issue(_Req(app), user)}"}


def seed_scenario(db: InMemorySession):
    day = datetime.now(IST).date() + timedelta(days=3)
    learner = Learner(
        id=str(uuid4()),
        name="Aarav Kulkarni",
        phone="+919820011223",
        pickup="Kothrud",
        documents={},
        licence_holder=False,
    )
    learner_user = User(
        id=str(uuid4()),
        email="aarav@firstgear.test",
        name="Aarav",
        password_hash=passwords.hash("learner-pass-1234"),
        role="learner",
        active=True,
        learner_id=learner.id,
    )
    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Desk",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    course = Course(
        id=str(uuid4()),
        name="Car Learner",
        fee_paise=750_000,
        lesson_minutes=45,
        lessons=20,
        vehicle_class="car",
        description="Car learner course",
    )
    enrollment = Enrollment(
        id=str(uuid4()),
        enquiry_id=str(uuid4()),
        learner_id=learner.id,
        course_id=course.id,
        credits=10,
    )
    inst = Instructor(
        id=str(uuid4()),
        name="Priya",
        qualification="car",
        gender="female",
        shifts=[["06:00", "20:00"]],
    )
    car7 = Vehicle(id=str(uuid4()), label="Car 7", vehicle_class="car", status="available")
    car2 = Vehicle(id=str(uuid4()), label="Car 2", vehicle_class="car", status="available")
    for obj in (learner, learner_user, desk, course, enrollment, inst, car7, car2):
        db.add(obj)
    db.commit()
    return day, learner, learner_user, desk, enrollment, inst, car7, car2


def test_car7_breakdown_reassign_and_recovery() -> None:
    db = InMemorySession()
    day, _learner, learner_user, desk, enrollment, inst, car7, car2 = seed_scenario(db)
    app, client = make_app_and_client(db)
    desk_hdr = auth_headers(app, desk)

    start = datetime.combine(day, time(7, 0), tzinfo=IST)
    booked = client.post(
        "/api/v1/bookings",
        json={
            "enrollment_id": enrollment.id,
            "slot_id": slot_id_for(start, inst.id, car7.id),
        },
        headers={**auth_headers(app, learner_user), "Idempotency-Key": "b08-book-1"},
    )
    assert booked.status_code == 201
    booking_id = booked.json()["id"]

    # Car 7 breaks down -> garage, and the lesson moves to a free car on its own
    incident = client.post(
        f"/api/v1/vehicles/{car7.id}/incidents",
        json={"reason": "Clutch cable snapped"},
        headers=desk_hdr,
    )
    assert incident.status_code == 200
    incident_id = incident.json()["id"]
    assert car7.status == "garage"

    moved = db.get(Booking, booking_id)
    assert (moved.vehicle_id, moved.status, moved.version) == (car2.id, "scheduled", 2)
    assert moved.instructor_id == inst.id
    change = incident.json()["data"]["changes"][0]
    assert (change["from_vehicle"], change["to_vehicle"]) == ("Car 7", "Car 2")
    assert any("now in Car 2" in n.message for n in db.tables[Notice].values())

    # Resolve incident -> Car 7 returns to available
    resolved = client.post(f"/api/v1/incidents/{incident_id}/resolve", headers=desk_hdr)
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "available"


def test_instructor_sickness_disrupts_and_allows_free_cancellation() -> None:
    db = InMemorySession()
    day, _learner, learner_user, desk, enrollment, inst, car7, _car2 = seed_scenario(db)
    app, client = make_app_and_client(db)
    desk_hdr = auth_headers(app, desk)

    start = datetime.combine(day, time(9, 0), tzinfo=IST)
    booked = create_booking_tx(
        db,
        user=learner_user,
        enrollment_id=enrollment.id,
        slot_id=slot_id_for(start, inst.id, car7.id),
        clock_now=start - timedelta(hours=10),
    )
    booking_id = booked["id"]

    res = client.post(
        f"/api/v1/instructors/{inst.id}/absences",
        params={"date": str(day)},
        headers=desk_hdr,
    )
    assert res.status_code == 200
    booking = db.get(Booking, booking_id)
    assert booking.status == "needs_reassignment"

    # Cancellation inside 3 hours costs 0 because it is staff disruption
    cancelled = cancel_booking_tx(
        db,
        user=learner_user,
        booking_id=booking_id,
        expected_version=booking.version,
        accepted_credit_cost=0,
        clock_now=start - timedelta(minutes=30),
    )
    assert cancelled["status"] == "cancelled"
    assert credit_summary(db, enrollment)["consumed"] == 0


@pytest.mark.parametrize(
    ("away", "cover", "moved"),
    [("male", "female", 1), ("female", "female", 1), ("female", "male", 0)],
)
def test_sick_instructor_lessons_go_to_a_suitable_colleague(away, cover, moved) -> None:
    db = InMemorySession()
    day, _learner, learner_user, desk, enrollment, inst, car7, _car2 = seed_scenario(db)
    inst.gender = away
    other = Instructor(
        id=str(uuid4()), name="Zoya", qualification="both", gender=cover, shifts=inst.shifts
    )
    db.add(other)
    start = datetime.combine(day, time(7, 0), tzinfo=IST)
    booked = create_booking_tx(
        db,
        user=learner_user,
        enrollment_id=enrollment.id,
        slot_id=slot_id_for(start, inst.id, car7.id),
        clock_now=start - timedelta(hours=10),
    )
    app, client = make_app_and_client(db)
    res = client.post(
        f"/api/v1/instructors/{inst.id}/absences",
        params={"date": str(day)},
        headers=auth_headers(app, desk),
    )
    assert res.json()["reassigned"] == moved
    booking = db.get(Booking, booked["id"])
    assert booking.instructor_id == (other.id if moved else inst.id)
    assert booking.status == ("scheduled" if moved else "needs_reassignment")


def test_failed_move_and_exact_180_minute_boundary() -> None:
    db = InMemorySession()
    day, _learner, learner_user, _desk, enrollment, inst, car7, _car2 = seed_scenario(db)

    other_learner = Learner(
        id=str(uuid4()),
        name="Diya",
        phone="+919820011224",
        pickup="Baner",
        documents={},
        licence_holder=False,
    )
    db.add(other_learner)
    start_1 = datetime.combine(day, time(10, 0), tzinfo=IST)
    start_2 = datetime.combine(day, time(11, 0), tzinfo=IST)
    booking = Booking(
        id=str(uuid4()),
        learner_id=learner_user.learner_id,
        enrollment_id=enrollment.id,
        instructor_id=inst.id,
        vehicle_id=car7.id,
        starts_at=start_1,
        ends_at=start_1 + timedelta(minutes=45),
        kind="lesson",
        status="scheduled",
        version=1,
    )
    blocker = Booking(
        id=str(uuid4()),
        learner_id=other_learner.id,
        enrollment_id=None,
        instructor_id=inst.id,
        vehicle_id=car7.id,
        starts_at=start_2,
        ends_at=start_2 + timedelta(minutes=45),
        kind="lesson",
        status="scheduled",
        version=1,
    )
    db.add(booking)
    db.add(blocker)
    db.commit()

    with pytest.raises(AppError) as err:
        move_booking_tx(
            db,
            user=learner_user,
            booking_id=booking.id,
            expected_version=1,
            slot_id=slot_id_for(start_2, inst.id, car7.id),
            action="reschedule",
            clock_now=start_1 - timedelta(hours=5),
        )
    assert err.value.code == "SLOT_UNAVAILABLE"
    assert booking.starts_at == start_1
    assert booking.version == 1

    # Exactly 180 minutes before start -> free cancellation (0 credits)
    res = cancel_booking_tx(
        db,
        user=learner_user,
        booking_id=booking.id,
        expected_version=1,
        accepted_credit_cost=0,
        clock_now=start_1 - timedelta(minutes=180),
    )
    assert res["status"] == "cancelled"
    assert credit_summary(db, enrollment)["consumed"] == 0


@pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL not configured; skipping live PostgreSQL concurrency test.",
)
def test_concurrent_postgresql_sessions_prevent_double_booking() -> None:
    engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    cleanup = []
    try:
        with factory() as setup:
            course = Course(
                name=f"B08 Test {uuid4().hex[:6]}",
                fee_paise=750_000,
                lesson_minutes=45,
                lessons=10,
                vehicle_class="car",
                description="Concurrency check",
            )
            l1 = Learner(name="L1", phone="+919820011101")
            l2 = Learner(name="L2", phone="+919820011102")
            setup.add_all([course, l1, l2])
            setup.flush()
            u1 = User(
                email=f"l1-{uuid4().hex[:6]}@test.local",
                name="L1",
                password_hash=passwords.hash("test-pass-1234"),
                role="learner",
                learner_id=l1.id,
            )
            u2 = User(
                email=f"l2-{uuid4().hex[:6]}@test.local",
                name="L2",
                password_hash=passwords.hash("test-pass-1234"),
                role="learner",
                learner_id=l2.id,
            )
            inst = Instructor(
                name=f"Inst-{uuid4().hex[:6]}",
                qualification="car",
                shifts=[["06:00", "20:00"]],
            )
            car = Vehicle(label=f"Car-{uuid4().hex[:6]}", vehicle_class="car")
            enquiry1 = Enquiry(learner_id=l1.id, course_id=course.id, source="walk-in")
            enquiry2 = Enquiry(learner_id=l2.id, course_id=course.id, source="walk-in")
            setup.add_all([u1, u2, inst, car, enquiry1, enquiry2])
            setup.flush()
            e1 = Enrollment(
                enquiry_id=enquiry1.id,
                learner_id=l1.id,
                course_id=course.id,
                credits=5,
            )
            e2 = Enrollment(
                enquiry_id=enquiry2.id,
                learner_id=l2.id,
                course_id=course.id,
                credits=5,
            )
            setup.add_all([e1, e2])
            setup.flush()
            cleanup = [
                (Booking, Booking.enrollment_id.in_([e1.id, e2.id])),
                (Enrollment, Enrollment.id.in_([e1.id, e2.id])),
                (Enquiry, Enquiry.id.in_([enquiry1.id, enquiry2.id])),
                (User, User.id.in_([u1.id, u2.id])),
                (Learner, Learner.id.in_([l1.id, l2.id])),
                (Course, Course.id == course.id),
                (Instructor, Instructor.id == inst.id),
                (Vehicle, Vehicle.id == car.id),
            ]
            setup.commit()

            day = datetime.now(IST).date() + timedelta(days=7)
            slot = slot_id_for(
                datetime.combine(day, time(7, 0), tzinfo=IST), inst.id, car.id
            )
            e1_id, e2_id, u1_id, u2_id = e1.id, e2.id, u1.id, u2.id

        barrier = Barrier(2)

        def race(user_id: str, enrollment_id: str) -> str:
            db: Session = factory()
            try:
                user = db.get(User, user_id)
                barrier.wait(timeout=10)
                create_booking_tx(
                    db,
                    user=user,
                    enrollment_id=enrollment_id,
                    slot_id=slot,
                )
                db.commit()
                return "created"
            except AppError as exc:
                db.rollback()
                return exc.code
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = sorted(
                pool.map(lambda args: race(*args), [(u1_id, e1_id), (u2_id, e2_id)])
            )
        assert outcomes == ["SLOT_UNAVAILABLE", "created"]
    finally:
        try:
            if cleanup:
                with factory.begin() as db:
                    for model, condition in cleanup:
                        db.execute(delete(model).where(condition))
        finally:
            engine.dispose()


def test_car_swap_keeps_absence_flag_retries_a_taken_car_and_names_the_test(monkeypatch) -> None:
    db = InMemorySession()
    day, learner, learner_user, desk, enrollment, inst, car7, car2 = seed_scenario(db)
    car3 = Vehicle(id=str(uuid4()), label="Car 3", vehicle_class="car", status="available")
    db.add(car3)
    start = datetime.combine(day, time(7, 0), tzinfo=IST)
    booked = create_booking_tx(
        db,
        user=learner_user,
        enrollment_id=enrollment.id,
        slot_id=slot_id_for(start, inst.id, car7.id),
        clock_now=start - timedelta(hours=10),
    )
    row = db.get(Booking, booked["id"])
    row.kind, row.status = "test", "needs_reassignment"
    db.add(Entry(kind="absence", instructor_id=inst.id, author=desk.id, data={"date": str(day)}))
    db.commit()

    # Another booking claims Car 2 first, so the database refuses it once.
    flush = db.flush

    def refuse_car2() -> None:
        if row.vehicle_id == car2.id:
            # What a real savepoint rollback would undo.
            row.vehicle_id, row.version = car7.id, row.version - 1
            raise IntegrityError("", {}, type("Taken", (Exception,), {"sqlstate": "23P01"})())
        flush()

    monkeypatch.setattr(db, "flush", refuse_car2)
    changes = move_to_another_car(db, [row])
    monkeypatch.undo()
    db.commit()

    assert (row.vehicle_id, row.status) == (car3.id, "needs_reassignment")
    assert changes[0]["to_vehicle"] == "Car 3"
    message = [n.message for n in db.tables[Notice].values()][-1]
    assert "driving test is now in Car 3" in message and "arranging your instructor" in message
