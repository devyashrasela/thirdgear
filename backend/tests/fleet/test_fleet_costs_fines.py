from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.jobs.reminders import enqueue_vehicle_alerts
from app.main import create_app
from app.models import (
    Action,
    Booking,
    Entry,
    Instructor,
    Learner,
    Revoked,
    User,
    Vehicle,
)
from app.modules.scheduling.rules import IST, TimeInterval, intervals_overlap
from app.modules.scheduling.service import _load_vehicle_blocks
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for B06 fleet costs and fine attribution tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Vehicle: {},
            Booking: {},
            Entry: {},
            Action: {},
            Instructor: {},
            Learner: {},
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
            op_name = getattr(criterion.operator, "__name__", "")
            col_name = criterion.left.name
            val = criterion.right.value
            if op_name == "in_op":
                rows = [r for r in rows if getattr(r, col_name) in val]
            elif op_name == "le":
                rows = [r for r in rows if getattr(r, col_name) <= val]
            elif op_name == "gt":
                rows = [r for r in rows if getattr(r, col_name) > val]
            else:
                rows = [r for r in rows if getattr(r, col_name) == val]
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


def test_vehicle_costs_and_fine_attribution_flow() -> None:
    db = InMemorySession()
    app, client = make_app_and_client(db)

    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Desk",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    learner = User(
        id=str(uuid4()),
        email="learner@firstgear.test",
        name="Aarav",
        password_hash=passwords.hash("learner-pass-1234"),
        role="learner",
        active=True,
        learner_id=str(uuid4()),
    )
    owner = User(
        id=str(uuid4()),
        email="owner@firstgear.test",
        name="Owner",
        password_hash=passwords.hash("owner-pass-1234"),
        role="owner",
        active=True,
    )
    car = Vehicle(id=str(uuid4()), label="Car 7", vehicle_class="car", status="available")
    start = datetime.now(IST) - timedelta(hours=2)
    booking = Booking(
        id=str(uuid4()),
        learner_id=learner.learner_id,
        instructor_id=str(uuid4()),
        vehicle_id=car.id,
        starts_at=start,
        ends_at=start + timedelta(minutes=45),
        status="complete",
        version=2,
    )
    person = Learner(id=learner.learner_id, name="Aarav", phone="+919800000010")
    for obj in (desk, owner, learner, car, booking, person):
        db.add(obj)
    db.commit()

    desk_hdr = auth_headers(app, desk)
    learner_hdr = auth_headers(app, learner)
    owner_hdr = auth_headers(app, owner)

    # Record and list vehicle costs
    assert (
        client.post(
            f"/api/v1/vehicles/{car.id}/costs",
            json={"note": "Brake pads", "amount_paise": 250000},
            headers=owner_hdr,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/vehicles/{car.id}/costs",
            json={"note": "Fuel", "amount_paise": 150000},
            headers=owner_hdr,
        ).status_code
        == 201
    )
    assert (
        client.get(f"/api/v1/vehicles/{car.id}/costs", headers=learner_hdr).status_code
        == 403
    )
    costs = client.get(f"/api/v1/vehicles/{car.id}/costs", headers=owner_hdr)
    assert costs.status_code == 200
    assert costs.json()["total_paise"] == 400000
    assert len(costs.json()["items"]) == 2

    # Expenses are owner-only; the desk keeps access to fines below.
    costs_url = f"/api/v1/vehicles/{car.id}/costs"
    assert client.get(costs_url, headers=desk_hdr).status_code == 403
    denied = client.post(costs_url, json={"note": "Fuel", "amount_paise": 1}, headers=desk_hdr)
    assert denied.status_code == 403

    # Fine matches booking as a suggestion only (no auto-attribution)
    fine_res = client.post(
        f"/api/v1/vehicles/{car.id}/fines",
        json={
            "note": "Red light challan",
            "amount_paise": 100000,
            "occurred_at": (start + timedelta(minutes=15)).isoformat(),
        },
        headers=desk_hdr,
    )
    assert fine_res.status_code == 201
    fine = fine_res.json()
    assert fine["data"]["possible_booking_id"] == booking.id
    assert fine["learner_id"] is None

    # List fines
    fines = client.get(f"/api/v1/vehicles/{car.id}/fines", headers=desk_hdr)
    assert fines.status_code == 200
    assert len(fines.json()["items"]) == 1

    # Learner denied attribution; office confirms driver
    assert (
        client.patch(
            f"/api/v1/fines/{fine['id']}",
            json={"status": "confirmed", "confirmed_learner_id": learner.learner_id},
            headers=learner_hdr,
        ).status_code
        == 403
    )
    confirmed = client.patch(
        f"/api/v1/fines/{fine['id']}",
        json={
            "status": "confirmed",
            "confirmed_learner_id": learner.learner_id,
            "confirmed_booking_id": booking.id,
            "note": "Verified with logbook",
        },
        headers=desk_hdr,
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["learner_id"] == learner.learner_id
    assert confirmed.json()["data"]["status"] == "confirmed"
    assert confirmed.json()["data"]["attribution_reviewed_by"] == desk.id


def test_due_dates_block_alert_once_and_costs_use_spend_day() -> None:
    db = InMemorySession()
    app, client = make_app_and_client(db)
    owner = User(id=str(uuid4()), email="o@x.test", name="Owner", password_hash="x", role="owner", active=True)
    today = datetime.now(IST).date()
    car = Vehicle(id=str(uuid4()), label="Car 9", vehicle_class="car", status="available", insurance_due=today + timedelta(days=5))
    db.add(owner)
    db.add(car)
    db.commit()
    hdr = auth_headers(app, owner)

    saved = client.patch(f"/api/v1/vehicles/{car.id}", json={"puc_due": str(today - timedelta(days=1)), "dual_controls": True}, headers=hdr)
    assert saved.status_code == 200
    assert saved.json()["papers"]["dual_controls"] is True
    due = client.get("/api/v1/fleet/summary", headers=hdr).json()["items"][0]["due"]
    assert {(d["what"], d["days"]) for d in due} == {("Insurance", 5), ("PUC", -1)}

    tomorrow = datetime.now(IST) + timedelta(days=1)
    lesson = TimeInterval(starts_at=tomorrow, ends_at=tomorrow + timedelta(minutes=45))
    assert any(v == car.id and intervals_overlap(lesson, b) for v, b in _load_vehicle_blocks(db))

    assert enqueue_vehicle_alerts(db) == 2
    assert enqueue_vehicle_alerts(db) == 0

    url = f"/api/v1/vehicles/{car.id}/costs"
    spent = today - timedelta(days=40)
    body = {"note": "Diesel", "amount_paise": 500, "category": "fuel", "odometer_km": 1200, "occurred_at": f"{spent}T12:00:00+05:30"}
    first = client.post(url, json=body, headers={**hdr, "Idempotency-Key": "c1"})
    again = client.post(url, json=body, headers={**hdr, "Idempotency-Key": "c1"})
    assert first.status_code == again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    assert client.post(url, json={"note": "Free", "amount_paise": 0}, headers=hdr).status_code == 422
    assert client.get(url, headers=hdr).json()["total_paise"] == 500
    assert client.get(f"{url}?start={today}", headers=hdr).json()["total_paise"] == 0
    assert client.get(f"{url}?start={spent}&end={spent}", headers=hdr).json()["total_paise"] == 500

    # The owner's report counts the cost on the day it was spent, not the day it was typed.
    report = "/api/v1/reports/summary"
    assert client.get(f"{report}?start={today}&end={today}", headers=hdr).json()["vehicle_costs"] == {}
    spent_day = client.get(f"{report}?start={spent}&end={spent}", headers=hdr)
    assert spent_day.json()["vehicle_costs"] == {"Car 9": 500}


def test_fine_matching_review_and_reporting() -> None:
    db = InMemorySession()
    app, client = make_app_and_client(db)
    owner = User(id=str(uuid4()), email="o@x.test", name="Owner", password_hash="x", role="owner", active=True)
    car = Vehicle(id=str(uuid4()), label="Car 4", vehicle_class="car", status="available")
    other = Vehicle(id=str(uuid4()), label="Car 5", vehicle_class="car", status="available")
    learner = Learner(id=str(uuid4()), name="Asha", phone="+919800000009")
    teacher = Instructor(id=str(uuid4()), name="Priya")
    start = datetime.now(IST) - timedelta(minutes=30)
    lesson = Booking(id=str(uuid4()), learner_id=learner.id, instructor_id=teacher.id, vehicle_id=other.id, starts_at=start, ends_at=start + timedelta(minutes=45), status="in_progress", version=2, kind="lesson")
    # The lesson left Car 4 for Car 5 ten minutes in.
    swap = Entry(id=str(uuid4()), kind="vehicle_swap", vehicle_id=car.id, author="system", data={"booking_id": lesson.id, "at": (start + timedelta(minutes=10)).isoformat()})
    for row in (owner, car, other, learner, teacher, lesson, swap):
        db.add(row)
    db.commit()
    hdr = auth_headers(app, owner)

    url = f"/api/v1/vehicles/{car.id}/fines"
    body = {"note": "Signal jump", "amount_paise": 50050, "occurred_at": (start + timedelta(minutes=5)).isoformat()}
    headers = {**hdr, "Idempotency-Key": "f1"}
    fine = client.post(url, json=body, headers=headers).json()
    assert client.post(url, json=body, headers=headers).json()["id"] == fine["id"]
    assert fine["data"]["possible_booking_id"] == lesson.id
    assert fine["data"]["status"] == "unassigned"
    after_swap = {**body, "occurred_at": (start + timedelta(minutes=20)).isoformat()}
    assert client.post(url, json=after_swap, headers=hdr).json()["data"]["possible_booking_id"] is None
    for bad in ({**body, "occurred_at": "2026-01-01T10:00:00"}, {"note": "x", "amount_paise": 5}):
        assert client.post(url, json=bad, headers=hdr).status_code == 422
    assert client.get("/api/v1/fleet/summary", headers=hdr).json()["items"][0]["unassigned_fines"] + client.get("/api/v1/fleet/summary", headers=hdr).json()["items"][1]["unassigned_fines"] == 2

    patch = f"/api/v1/fines/{fine['id']}"
    for wrong, code in (
        ({"status": "confirmed", "confirmed_learner_id": "nobody"}, 404),
        ({"status": "confirmed", "confirmed_booking_id": "nothing"}, 404),
        ({"status": "confirmed"}, 422),
        ({"status": "confirmed", "confirmed_learner_id": learner.id, "confirmed_instructor_id": teacher.id}, 422),
    ):
        assert client.patch(patch, json=wrong, headers=hdr).status_code == code
    disputed = client.patch(patch, json={"status": "disputed", "note": "Learner denies it"}, headers=hdr).json()
    assert (disputed["data"]["status"], disputed["data"]["note"], disputed["data"]["review_note"]) == ("disputed", "Signal jump", "Learner denies it")
    staff = client.patch(patch, json={"status": "resolved", "confirmed_instructor_id": teacher.id}, headers=hdr).json()
    assert (staff["driver_name"], staff["learner_id"], staff["instructor_id"]) == ("Priya", None, teacher.id)

    today = datetime.now(IST).date()
    report = client.get(f"/api/v1/reports/summary?start={today - timedelta(days=1)}&end={today}", headers=hdr).json()
    assert report["fines"] == {"count": 2, "total_paise": 100100, "unassigned": 1, "by_vehicle": {"Car 4": 100100}}


def test_breakdown_frequency_uses_the_day_it_happened() -> None:
    db = InMemorySession()
    app, client = make_app_and_client(db)
    owner = User(id=str(uuid4()), email="o@x.test", name="Owner", password_hash="x", role="owner", active=True)
    calm = Vehicle(id=str(uuid4()), label="Car 1", vehicle_class="car", status="available")
    faulty = Vehicle(id=str(uuid4()), label="Car 2", vehicle_class="car", status="available")
    for row in (owner, calm, faulty):
        db.add(row)
    now_ist = datetime.now(IST)
    today = now_ist.date()
    for car, days_ago in ((calm, 90), (faulty, 0), (faulty, 89), (faulty, -1)):
        when = (now_ist - timedelta(days=days_ago)).isoformat()
        db.add(Entry(id=str(uuid4()), kind="incident", vehicle_id=car.id, author=owner.id, data={"status": "resolved", "occurred_at": when}))
    db.commit()
    hdr = auth_headers(app, owner)

    calm_row, faulty_row = client.get("/api/v1/fleet/summary", headers=hdr).json()["items"]
    assert (calm_row["breakdowns"], calm_row["breakdowns_90d"], calm_row["repeat_breakdowns"]) == (1, 0, False)
    assert (faulty_row["breakdowns"], faulty_row["breakdowns_90d"], faulty_row["repeat_breakdowns"]) == (3, 2, True)

    report = client.get(f"/api/v1/reports/summary?start={today - timedelta(days=90)}&end={today}", headers=hdr).json()
    assert list(report["breakdowns"].items()) == [("Car 2", 2), ("Car 1", 1)]
    assert report["breakdown_stats"][0] == {"vehicle": "Car 2", "breakdowns": 2, "completed_lessons": 0, "per_100_lessons": None, "repeat": True}

    future = client.post(f"/api/v1/vehicles/{calm.id}/incidents", json={"reason": "x", "occurred_at": (now_ist + timedelta(days=1)).isoformat()}, headers=hdr)
    assert future.status_code == 422
