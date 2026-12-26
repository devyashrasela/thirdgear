from datetime import date, datetime, time, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import Booking, Entry, Instructor, Notice, Revoked, User, Vehicle
from app.modules.resources.seed import seed_operations
from app.modules.scheduling.rules import IST
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for B02 resources unit tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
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
            if getattr(criterion.operator, "__name__", "") == "in_op":
                rows = [r for r in rows if getattr(r, col_name) in val]
            else:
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

    token = issue(_Req(app), user)
    return {"Authorization": f"Bearer {token}"}


def seed_actors(db: InMemorySession) -> dict[str, User]:
    users = {
        "owner": User(
            id=str(uuid4()),
            email="owner@firstgear.test",
            name="Owner",
            password_hash=passwords.hash("owner-pass-1234"),
            role="owner",
            active=True,
        ),
        "receptionist": User(
            id=str(uuid4()),
            email="desk@firstgear.test",
            name="Desk",
            password_hash=passwords.hash("desk-pass-1234"),
            role="receptionist",
            active=True,
        ),
        "instructor": User(
            id=str(uuid4()),
            email="inst@firstgear.test",
            name="Rohan",
            password_hash=passwords.hash("inst-pass-1234"),
            role="instructor",
            active=True,
        ),
        "learner": User(
            id=str(uuid4()),
            email="learner@firstgear.test",
            name="Aarav",
            password_hash=passwords.hash("learner-pass-1234"),
            role="learner",
            active=True,
            learner_id=str(uuid4()),
        ),
    }
    for user in users.values():
        db.add(user)
    db.flush()
    return users


def test_seed_operations_is_idempotent_and_uses_relative_dates() -> None:
    db = InMemorySession()
    seed_operations(db)
    db.commit()

    assert len(db.tables[Vehicle]) == 18
    cars = [v for v in db.tables[Vehicle].values() if v.vehicle_class == "car"]
    scooters = [v for v in db.tables[Vehicle].values() if v.vehicle_class == "scooter"]
    assert len(cars) == 12
    assert len(scooters) == 6
    assert any(v.label == "Car 7" for v in cars)
    assert len(db.tables[Instructor]) == 10
    today = datetime.now(IST).date()
    assert all(v.insurance_due > today for v in db.tables[Vehicle].values())

    # Second run creates no duplicates
    seed_operations(db)
    db.commit()
    assert len(db.tables[Vehicle]) == 18
    assert len(db.tables[Instructor]) == 10


def test_vehicle_crud_duplicate_rejection_and_role_checks() -> None:
    db = InMemorySession()
    users = seed_actors(db)
    app, client = make_app_and_client(db)

    # Unauthenticated denied
    assert client.get("/api/v1/vehicles").status_code == 401

    # Learner denied staff endpoints
    learner_hdr = auth_headers(app, users["learner"])
    assert client.get("/api/v1/vehicles", headers=learner_hdr).status_code == 403
    assert (
        client.post(
            "/api/v1/vehicles",
            json={"label": "Car X", "vehicle_class": "car"},
            headers=learner_hdr,
        ).status_code
        == 403
    )

    desk_hdr = auth_headers(app, users["receptionist"])
    created = client.post(
        "/api/v1/vehicles",
        json={"label": "Car 7", "vehicle_class": "car"},
        headers=desk_hdr,
    )
    assert created.status_code == 201
    vid = created.json()["id"]

    # Duplicate label rejected
    dup = client.post(
        "/api/v1/vehicles",
        json={"label": "Car 7", "vehicle_class": "car"},
        headers=desk_hdr,
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "DUPLICATE_VEHICLE"

    # Instructor can read fleet but cannot mutate
    inst_hdr = auth_headers(app, users["instructor"])
    assert client.get(f"/api/v1/vehicles/{vid}", headers=inst_hdr).status_code == 200
    assert (
        client.patch(
            f"/api/v1/vehicles/{vid}",
            json={"status": "garage"},
            headers=inst_hdr,
        ).status_code
        == 403
    )

    # Office can update status
    updated = client.patch(
        f"/api/v1/vehicles/{vid}",
        json={"status": "garage"},
        headers=desk_hdr,
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "garage"


def test_vehicle_block_validates_interval_and_disrupts_only_overlapping_bookings() -> None:
    db = InMemorySession()
    users = seed_actors(db)
    app, client = make_app_and_client(db)
    desk_hdr = auth_headers(app, users["receptionist"])

    day = datetime.now(IST).date() + timedelta(days=2)
    car = Vehicle(id=str(uuid4()), label="Car 7", vehicle_class="car", status="available")
    inst = Instructor(id=str(uuid4()), name="Rohan", qualification="car")
    db.add(car)
    db.add(inst)

    overlapping = Booking(
        id=str(uuid4()),
        learner_id=users["learner"].learner_id,
        instructor_id=inst.id,
        vehicle_id=car.id,
        starts_at=datetime.combine(day, time(8, 0), tzinfo=IST),
        ends_at=datetime.combine(day, time(8, 45), tzinfo=IST),
        status="scheduled",
        version=1,
    )
    adjacent = Booking(
        id=str(uuid4()),
        learner_id=users["learner"].learner_id,
        instructor_id=inst.id,
        vehicle_id=car.id,
        starts_at=datetime.combine(day, time(9, 0), tzinfo=IST),
        ends_at=datetime.combine(day, time(9, 45), tzinfo=IST),
        status="scheduled",
        version=1,
    )
    db.add(overlapping)
    db.add(adjacent)
    db.commit()

    # Naive or reversed interval rejected
    bad = client.post(
        f"/api/v1/vehicles/{car.id}/blocks",
        json={
            "starts_at": datetime.combine(day, time(10, 0), tzinfo=IST).isoformat(),
            "ends_at": datetime.combine(day, time(9, 0), tzinfo=IST).isoformat(),
            "reason": "Garage check",
        },
        headers=desk_hdr,
    )
    assert bad.status_code == 422

    # Block 08:00-09:00 disrupts overlapping booking, preserves adjacent 09:00-09:45
    res = client.post(
        f"/api/v1/vehicles/{car.id}/blocks",
        json={
            "starts_at": datetime.combine(day, time(8, 0), tzinfo=IST).isoformat(),
            "ends_at": datetime.combine(day, time(9, 0), tzinfo=IST).isoformat(),
            "reason": "Brake service",
        },
        headers=desk_hdr,
    )
    assert res.status_code == 201
    assert overlapping.status == "needs_reassignment"
    assert overlapping.version == 2
    assert adjacent.status == "scheduled"
    assert adjacent.version == 1
    assert len(db.tables[Notice]) == 1


def test_instructor_shifts_validation_and_ownership() -> None:
    db = InMemorySession()
    users = seed_actors(db)
    app, client = make_app_and_client(db)
    desk_hdr = auth_headers(app, users["receptionist"])
    inst_hdr = auth_headers(app, users["instructor"])

    own = Instructor(
        id=str(uuid4()),
        name="Rohan",
        qualification="both",
        user_id=users["instructor"].id,
        shifts=[["06:00", "12:00"]],
    )
    other = Instructor(
        id=str(uuid4()),
        name="Meera",
        qualification="car",
        user_id=str(uuid4()),
        shifts=[["08:00", "14:00"]],
    )
    db.add(own)
    db.add(other)
    db.commit()

    # Instructor can read own shifts but not another instructor's
    assert (
        client.get(f"/api/v1/instructors/{own.id}/shifts", headers=inst_hdr).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/instructors/{other.id}/shifts", headers=inst_hdr).status_code
        == 403
    )

    # Overlapping shifts rejected
    overlap = client.post(
        f"/api/v1/instructors/{own.id}/shifts",
        json={
            "shifts": [
                {"start": "06:00", "end": "12:00"},
                {"start": "11:30", "end": "15:00"},
            ]
        },
        headers=desk_hdr,
    )
    assert overlap.status_code == 422
    assert overlap.json()["error"]["code"] == "SHIFT_OVERLAP"

    # Non-overlapping shifts saved
    saved = client.post(
        f"/api/v1/instructors/{own.id}/shifts",
        json={
            "shifts": [
                {"start": "06:00", "end": "12:00"},
                {"start": "15:00", "end": "20:00"},
            ]
        },
        headers=desk_hdr,
    )
    assert saved.status_code == 200
    assert saved.json()["shifts"] == [["06:00", "12:00"], ["15:00", "20:00"]]

    # Absence is idempotent per date and disrupts that IST day's bookings
    target_day = date.today() + timedelta(days=3)
    b = Booking(
        id=str(uuid4()),
        learner_id=users["learner"].learner_id,
        instructor_id=own.id,
        vehicle_id=str(uuid4()),
        starts_at=datetime.combine(target_day, time(7, 0), tzinfo=IST),
        ends_at=datetime.combine(target_day, time(7, 45), tzinfo=IST),
        status="scheduled",
        version=1,
    )
    db.add(b)
    db.commit()

    assert (
        client.post(
            f"/api/v1/instructors/{own.id}/absences",
            params={"date": str(target_day)},
            headers=desk_hdr,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/instructors/{own.id}/absences",
            params={"date": str(target_day)},
            headers=desk_hdr,
        ).status_code
        == 200
    )
    absences = client.get(f"/api/v1/instructors/{own.id}/absences", headers=inst_hdr)
    assert absences.status_code == 200
    assert len(absences.json()["items"]) == 1
    assert b.status == "needs_reassignment"
