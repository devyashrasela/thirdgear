from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.errors import AppError
from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Booking,
    Course,
    Enrollment,
    Entry,
    Instructor,
    Notice,
    Revoked,
    User,
    Vehicle,
)
from app.modules.scheduling.rules import IST
from app.modules.scheduling.service import (
    handle_exclusion_error,
    parse_slot_id,
    reserve_trial,
)
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for B03 availability and trial reservation tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Course: {},
            Enrollment: {},
            Instructor: {},
            Vehicle: {},
            Booking: {},
            Entry: {},
            Notice: {},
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
                obj.shifts = [["06:00", "12:00"], ["15:00", "20:00"]]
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
    course = Course(
        id=str(uuid4()),
        name="Car Learner",
        fee_paise=750_000,
        lesson_minutes=45,
        lessons=20,
        vehicle_class="car",
        description="Car learner course",
    )
    learner_user = User(
        id=str(uuid4()),
        email="learner@firstgear.test",
        name="Aarav",
        password_hash=passwords.hash("learner-pass-1234"),
        role="learner",
        active=True,
        learner_id=str(uuid4()),
    )
    other_learner_user = User(
        id=str(uuid4()),
        email="other@firstgear.test",
        name="Diya",
        password_hash=passwords.hash("other-pass-1234"),
        role="learner",
        active=True,
        learner_id=str(uuid4()),
    )
    enrollment = Enrollment(
        id=str(uuid4()),
        enquiry_id=str(uuid4()),
        learner_id=learner_user.learner_id,
        course_id=course.id,
        credits=20,
    )
    inst = Instructor(
        id=str(uuid4()),
        name="Priya",
        qualification="car",
        gender="female",
        shifts=[["06:00", "12:00"]],
    )
    car = Vehicle(
        id=str(uuid4()),
        label="Car 7",
        vehicle_class="car",
        status="available",
    )
    for obj in (course, learner_user, other_learner_user, enrollment, inst, car):
        db.add(obj)
    db.commit()
    return day, course, learner_user, other_learner_user, enrollment, inst, car


def test_availability_excludes_vehicle_blocks_absences_and_enforces_scope() -> None:
    db = InMemorySession()
    day, course, learner, other, enrollment, inst, car = seed_world(db)
    app, client = make_app_and_client(db)

    # Vehicle block 07:00-08:00 removes overlapping slots
    db.add(
        Entry(
            kind="vehicle_block",
            vehicle_id=car.id,
            author="staff-1",
            data={
                "starts_at": datetime.combine(day, time(7, 0), tzinfo=IST).isoformat(),
                "ends_at": datetime.combine(day, time(8, 0), tzinfo=IST).isoformat(),
                "reason": "Inspection",
            },
        )
    )
    db.commit()

    # Other learner denied
    denied = client.get(
        "/api/v1/availability",
        params={"enrollment_id": enrollment.id, "date": str(day)},
        headers=auth_headers(app, other),
    )
    assert denied.status_code == 403

    res = client.get(
        "/api/v1/availability",
        params={
            "enrollment_id": enrollment.id,
            "date": str(day),
            "from": "06:00",
            "to": "09:00",
            "preference": "female",
        },
        headers=auth_headers(app, learner),
    )
    assert res.status_code == 200
    slots = res.json()["slots"]
    # 06:00-06:45 passes, 06:15-07:00 passes (adjacent to 07:00 block),
    # 06:30..07:45 overlap block, 08:00-08:45 and 08:15-09:00 pass.
    starts = [datetime.fromisoformat(s["starts_at"]).astimezone(IST).time() for s in slots]
    assert starts == [time(6, 0), time(6, 15), time(8, 0), time(8, 15)]
    assert all(s["instructor_name"] == "Priya" and s["vehicle_label"] == "Car 7" for s in slots)

    # Absence removes all slots on that day
    db.add(
        Entry(
            kind="absence",
            instructor_id=inst.id,
            author="staff-1",
            data={"date": str(day)},
        )
    )
    db.commit()
    empty = client.get(
        "/api/v1/availability",
        params={"enrollment_id": enrollment.id, "date": str(day)},
        headers=auth_headers(app, learner),
    )
    assert empty.status_code == 200
    assert empty.json()["slots"] == []


def test_reserve_trial_and_conflict_handling() -> None:
    db = InMemorySession()
    day, course, learner, _other, _enrollment, inst, car = seed_world(db)
    start = datetime.combine(day, time(7, 0), tzinfo=IST)
    slot_id = f"{int(start.astimezone(timezone.utc).timestamp())}.{inst.id}.{car.id}"

    booking = reserve_trial(
        db,
        learner_id=learner.learner_id,
        course=course,
        slot_id=slot_id,
        pickup_requested=True,
    )
    assert booking.kind == "trial"
    assert booking.status == "scheduled"
    assert booking.enrollment_id is None
    assert len(db.tables[Notice]) == 1

    # Second reservation for the same slot fails with 409 SLOT_UNAVAILABLE
    with pytest.raises(AppError) as exc_info:
        reserve_trial(
            db,
            learner_id=str(uuid4()),
            course=course,
            slot_id=slot_id,
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "SLOT_UNAVAILABLE"

    # Malformed slot ID fails with 422 INVALID_SLOT
    with pytest.raises(AppError) as bad_slot:
        parse_slot_id("not-a-slot")
    assert bad_slot.value.status_code == 422
    assert bad_slot.value.code == "INVALID_SLOT"


def test_handle_exclusion_error_maps_23p01_to_slot_unavailable() -> None:
    class _FakeOrig(Exception):
        sqlstate = "23P01"

    exc = IntegrityError("INSERT", {}, _FakeOrig("overlap"))
    with pytest.raises(AppError) as mapped:
        handle_exclusion_error(exc)
    assert mapped.value.status_code == 409
    assert mapped.value.code == "SLOT_UNAVAILABLE"
