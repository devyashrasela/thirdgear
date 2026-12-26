from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import Booking, Entry, Revoked, User, Vehicle
from app.modules.scheduling.rules import IST
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for B06 fleet costs and fine attribution tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Vehicle: {},
            Booking: {},
            Entry: {},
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
    for obj in (desk, owner, learner, car, booking):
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
        == 200
    )
    assert (
        client.post(
            f"/api/v1/vehicles/{car.id}/costs",
            json={"note": "Fuel", "amount_paise": 150000},
            headers=owner_hdr,
        ).status_code
        == 200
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
    assert fine_res.status_code == 200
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
