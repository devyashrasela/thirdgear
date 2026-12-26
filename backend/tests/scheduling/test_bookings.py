from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Action,
    Booking,
    Course,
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
    credit_summary,
    move_booking_tx,
)
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for B04 booking lifecycle tests."""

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
            col_name = criterion.left.name
            val = criterion.right.value
            rows = [r for r in rows if getattr(r, col_name) == val]
        for order in getattr(stmt, "_order_by_clauses", ()):
            col_name = order.name
            rows.sort(key=lambda r: getattr(r, col_name))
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


def seed_world(db: InMemorySession):
    day = datetime.now(IST).date() + timedelta(days=5)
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
    desk_user = User(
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
    car = Vehicle(
        id=str(uuid4()),
        label="Car 7",
        vehicle_class="car",
        status="available",
    )
    for obj in (learner, learner_user, desk_user, course, enrollment, inst, car):
        db.add(obj)
    db.commit()
    return day, learner_user, desk_user, enrollment, inst, car


def test_booking_idempotency_key_reuse_and_conflict() -> None:
    db = InMemorySession()
    day, learner_user, desk_user, enrollment, inst, car = seed_world(db)
    app, client = make_app_and_client(db)

    slot = slot_id_for(datetime.combine(day, time(7, 0), tzinfo=IST), inst.id, car.id)
    other_slot = slot_id_for(
        datetime.combine(day, time(8, 0), tzinfo=IST), inst.id, car.id
    )
    headers = {**auth_headers(app, learner_user), "Idempotency-Key": "book-key-1"}

    first = client.post(
        "/api/v1/bookings",
        json={"enrollment_id": enrollment.id, "slot_id": slot, "pickup_requested": True},
        headers=headers,
    )
    assert first.status_code == 201
    assert first.json()["remaining_unreserved"] == 9
    assert len(db.tables[Booking]) == 1

    # Retry with same key and payload returns identical result with no extra write
    retry = client.post(
        "/api/v1/bookings",
        json={"enrollment_id": enrollment.id, "slot_id": slot, "pickup_requested": True},
        headers=headers,
    )
    assert retry.status_code == 201
    assert retry.json()["id"] == first.json()["id"]
    assert len(db.tables[Booking]) == 1

    # Reusing key with different payload -> 409 KEY_REUSED
    reused = client.post(
        "/api/v1/bookings",
        json={"enrollment_id": enrollment.id, "slot_id": other_slot},
        headers=headers,
    )
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "KEY_REUSED"

    # Different key for the same slot -> 409 SLOT_UNAVAILABLE
    conflict = client.post(
        "/api/v1/bookings",
        json={"enrollment_id": enrollment.id, "slot_id": slot},
        headers={**auth_headers(app, desk_user), "Idempotency-Key": "book-key-2"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "SLOT_UNAVAILABLE"

    # Credit summary tracks reserved and remaining separately
    assert credit_summary(db, enrollment) == {
        "total": 10,
        "reserved": 1,
        "consumed": 0,
        "remaining_unreserved": 9,
    }


def test_failed_move_preserves_original_and_late_cancel_rules() -> None:
    db = InMemorySession()
    day, learner_user, desk_user, enrollment, inst, car = seed_world(db)

    start_1 = datetime.combine(day, time(10, 0), tzinfo=IST)
    start_2 = datetime.combine(day, time(12, 0), tzinfo=IST)
    original = Booking(
        id=str(uuid4()),
        learner_id=learner_user.learner_id,
        enrollment_id=enrollment.id,
        instructor_id=inst.id,
        vehicle_id=car.id,
        starts_at=start_1,
        ends_at=start_1 + timedelta(minutes=45),
        kind="lesson",
        status="scheduled",
        version=1,
    )
    other_learner = Learner(
        id=str(uuid4()),
        name="Diya Sharma",
        phone="+919820011224",
        pickup="Baner",
        documents={},
        licence_holder=False,
    )
    occupied = Booking(
        id=str(uuid4()),
        learner_id=other_learner.id,
        enrollment_id=None,
        instructor_id=inst.id,
        vehicle_id=car.id,
        starts_at=start_2,
        ends_at=start_2 + timedelta(minutes=45),
        kind="lesson",
        status="scheduled",
        version=1,
    )
    db.add(other_learner)
    db.add(original)
    db.add(occupied)
    db.commit()

    # Failed move into occupied slot preserves original booking untouched
    with pytest.raises(AppError) as exc_info:
        move_booking_tx(
            db,
            user=learner_user,
            booking_id=original.id,
            expected_version=1,
            slot_id=slot_id_for(start_2, inst.id, car.id),
            action="reschedule",
            clock_now=start_1 - timedelta(hours=5),
        )
    assert exc_info.value.code == "SLOT_UNAVAILABLE"
    assert original.starts_at == start_1
    assert original.version == 1
    assert original.status == "scheduled"

    # Learner cannot self-reschedule inside 180 minutes
    with pytest.raises(AppError) as late_move:
        move_booking_tx(
            db,
            user=learner_user,
            booking_id=original.id,
            expected_version=1,
            slot_id=slot_id_for(start_1 + timedelta(hours=4), inst.id, car.id),
            action="reschedule",
            clock_now=start_1 - timedelta(minutes=179),
        )
    assert late_move.value.code == "LATE_MOVE"

    # Learner cannot reassign
    with pytest.raises(AppError) as denied_reassign:
        move_booking_tx(
            db,
            user=learner_user,
            booking_id=original.id,
            expected_version=1,
            slot_id=slot_id_for(start_1 + timedelta(hours=4), inst.id, car.id),
            action="reassign",
            clock_now=start_1 - timedelta(hours=5),
        )
    assert denied_reassign.value.status_code == 403

    # Stale version rejected
    with pytest.raises(AppError) as stale:
        cancel_booking_tx(
            db,
            user=learner_user,
            booking_id=original.id,
            expected_version=99,
            accepted_credit_cost=0,
            clock_now=start_1 - timedelta(hours=5),
        )
    assert stale.value.code == "STALE_VERSION"

    # Late cancellation inside 180 minutes requires accepted_credit_cost=1
    with pytest.raises(AppError) as confirm:
        cancel_booking_tx(
            db,
            user=learner_user,
            booking_id=original.id,
            expected_version=1,
            accepted_credit_cost=0,
            clock_now=start_1 - timedelta(minutes=179),
        )
    assert confirm.value.code == "CONFIRMATION_CHANGED"

    cancelled = cancel_booking_tx(
        db,
        user=learner_user,
        booking_id=original.id,
        expected_version=1,
        accepted_credit_cost=1,
        clock_now=start_1 - timedelta(minutes=179),
    )
    assert cancelled["status"] == "late_cancelled"
    assert cancelled["version"] == 2
    assert credit_summary(db, enrollment)["consumed"] == 1
    assert credit_summary(db, enrollment)["reserved"] == 0

    # Staff disruption (needs_reassignment) cancels for 0 credits even inside 3h
    occupied.status = "needs_reassignment"
    free_cancel = cancel_booking_tx(
        db,
        user=desk_user,
        booking_id=occupied.id,
        expected_version=1,
        accepted_credit_cost=0,
        clock_now=start_2 - timedelta(minutes=30),
    )
    assert free_cancel["status"] == "cancelled"


def test_a_lesson_completed_early_still_occupies_instructor_and_learner() -> None:
    db = InMemorySession()
    day, _learner_user, desk_user, enrollment, inst, car = seed_world(db)
    start = datetime.combine(day, time(10, 0), tzinfo=IST)
    db.add(
        Booking(
            id=str(uuid4()),
            learner_id=enrollment.learner_id,
            enrollment_id=enrollment.id,
            instructor_id=inst.id,
            vehicle_id=car.id,
            starts_at=start,
            ends_at=start + timedelta(minutes=45),
            kind="lesson",
            status="complete",
            version=2,
        )
    )
    db.commit()
    app, client = make_app_and_client(db)

    response = client.post(
        "/api/v1/bookings",
        json={
            "enrollment_id": enrollment.id,
            "slot_id": slot_id_for(start + timedelta(minutes=15), inst.id, car.id),
        },
        headers={**auth_headers(app, desk_user), "Idempotency-Key": "overlap-1"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "SLOT_UNAVAILABLE"


def test_learner_books_an_extra_class_once_after_accepting_the_fee() -> None:
    db = InMemorySession()
    day, learner_user, _desk, enrollment, inst, car = seed_world(db)
    app, client = make_app_and_client(db)
    body = {
        "enrollment_id": enrollment.id,
        "slot_id": slot_id_for(datetime.combine(day, time(7, 0), tzinfo=IST), inst.id, car.id),
    }

    def book(key: str, **extra: int):
        return client.post(
            "/api/v1/bookings",
            json={**body, **extra},
            headers={**auth_headers(app, learner_user), "Idempotency-Key": key},
        )

    wrong = book("extra-0", accept_extra_paise=100)
    assert wrong.status_code == 409
    assert wrong.json()["error"]["code"] == "CONFIRMATION_CHANGED"

    first = book("extra-1", accept_extra_paise=45_000)
    retry = book("extra-1", accept_extra_paise=45_000)
    assert first.status_code == 201
    assert first.json()["kind"] == "extra"
    assert first.json()["remaining_unreserved"] == 10
    assert retry.json()["id"] == first.json()["id"]
    charges = [e for e in db.tables[Entry].values() if e.kind == "charge"]
    assert [e.data["amount_paise"] for e in charges] == [45_000]

    # With no credits left, the fee still has to be accepted first.
    enrollment.credits = 0
    body["slot_id"] = slot_id_for(
        datetime.combine(day, time(9, 0), tzinfo=IST), inst.id, car.id
    )
    refused = book("extra-2")
    assert refused.json()["error"]["code"] == "NO_CREDITS"
    assert book("extra-3", accept_extra_paise=45_000).status_code == 201
