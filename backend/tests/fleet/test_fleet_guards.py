"""Guards on changing, blocking and costing a vehicle (issue #73)."""

from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy.dialects import postgresql

from app.models import Booking, Entry, Instructor, Learner, User, Vehicle
from app.modules.scheduling.rules import IST
from app.modules.scheduling.service import _load_vehicle_blocks
from app.routers import files
from tests.fleet.test_fleet_costs_fines import (
    InMemorySession,
    auth_headers,
    make_app_and_client,
)


def school():
    db = InMemorySession()
    app, client = make_app_and_client(db)
    owner = User(id=str(uuid4()), email="o@x.test", name="Owner", password_hash="x", role="owner", active=True)
    car = Vehicle(id=str(uuid4()), label="Car 2", vehicle_class="car", status="available")
    learner = Learner(id=str(uuid4()), name="Asha", phone="+919800000009")
    teacher = Instructor(id=str(uuid4()), name="Priya")
    start = datetime.now(IST) + timedelta(days=3)
    lesson = Booking(id=str(uuid4()), learner_id=learner.id, instructor_id=teacher.id, vehicle_id=car.id, starts_at=start, ends_at=start + timedelta(minutes=45), status="scheduled", version=1, kind="lesson")
    for row in (owner, car, learner, teacher, lesson):
        db.add(row)
    db.commit()
    return db, client, auth_headers(app, owner), car, lesson


def test_lapsed_papers_flag_booked_lessons_but_dates_ahead_do_not() -> None:
    db, client, hdr, car, lesson = school()
    url = f"/api/v1/vehicles/{car.id}"
    today = datetime.now(IST).date()

    ahead = client.patch(url, json={"puc_due": str(today + timedelta(days=1))}, headers=hdr)
    assert (ahead.json()["flagged"], lesson.status) == (0, "scheduled")
    past = client.patch(url, json={"puc_due": str(today - timedelta(days=1))}, headers=hdr)
    assert (past.json()["flagged"], lesson.status, lesson.version) == (1, "needs_reassignment", 2)
    assert client.patch(url, json={"puc_due": "0026-01-01"}, headers=hdr).status_code == 422


def test_names_and_open_breakdowns_are_guarded() -> None:
    db, client, hdr, car, lesson = school()
    url = f"/api/v1/vehicles/{car.id}"

    twin = {"label": "car 2", "vehicle_class": "car"}
    assert client.post("/api/v1/vehicles", json=twin, headers=hdr).status_code == 409
    assert client.patch(url, json={"label": "CAR 2"}, headers=hdr).status_code == 200

    incident = client.post(f"{url}/incidents", json={"reason": "Flat"}, headers=hdr).json()
    assert client.patch(url, json={"status": "available"}, headers=hdr).status_code == 409
    client.patch(url, json={"status": "inactive"}, headers=hdr)
    client.post(f"/api/v1/incidents/{incident['id']}/resolve", headers=hdr)
    assert car.status == "inactive"
    assert client.post(f"{url}/incidents", json={"reason": "x"}, headers=hdr).status_code == 409


def test_blocks_can_be_cancelled_and_wrong_costs_removed() -> None:
    db, client, hdr, car, lesson = school()
    url = f"/api/v1/vehicles/{car.id}"
    start = datetime.now(IST) + timedelta(days=5)
    window = {"starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=1)).isoformat(), "reason": "Tyres"}
    old = {**window, "starts_at": (start - timedelta(days=9)).isoformat(), "ends_at": (start - timedelta(days=8)).isoformat()}

    assert client.post(f"{url}/blocks", json=old, headers=hdr).status_code == 422
    headers = {**hdr, "Idempotency-Key": "b1"}
    block = client.post(f"{url}/blocks", json=window, headers=headers).json()
    assert client.post(f"{url}/blocks", json=window, headers=headers).json()["id"] == block["id"]
    assert client.post(f"{url}/blocks", json=window, headers=hdr).status_code == 409
    assert client.post(f"{url}/blocks/{block['id']}/cancel", headers=hdr).status_code == 200
    assert client.get(f"{url}/blocks", headers=hdr).json()["items"] == []
    assert not _load_vehicle_blocks(db)

    cost = client.post(f"{url}/costs", json={"note": "Fuel", "amount_paise": 500}, headers=hdr).json()
    assert client.post(f"{url}/costs/{cost['id']}/void", headers=hdr).status_code == 200
    assert client.get(f"{url}/costs", headers=hdr).json()["total_paise"] == 0
    assert db.get(Entry, cost["id"]) is not None

    later = (datetime.now(IST) + timedelta(days=1)).isoformat()
    bad = {"note": "x", "amount_paise": 1, "occurred_at": later}
    for kind in ("costs", "fines"):
        assert client.post(f"{url}/{kind}", json=bad, headers=hdr).status_code == 422


def test_file_list_query_leaves_the_content_behind() -> None:
    class Spy:
        def execute(self, query):
            self.sql = str(query.compile(dialect=postgresql.dialect()))
            return []

    spy = Spy()
    assert files.listing(spy, "v", files.VEHICLE_KIND) == {"items": []}
    assert "entries.data AS" not in spy.sql and "entries.vehicle_id" in spy.sql
