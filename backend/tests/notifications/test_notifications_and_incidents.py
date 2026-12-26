from datetime import datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.jobs.reminders import enqueue_lesson_reminders
from app.main import create_app
from app.models import Booking, Entry, Link, Notice, Revoked, User, Vehicle
from app.modules.notifications.service import claim_notifications
from app.modules.scheduling.rules import IST
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for incidents, notifications, and reminder job tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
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
        if isinstance(obj, Notice) and obj.status is None:
            obj.status = "pending"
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
            many = getattr(criterion.operator, "__name__", "") == "in_op"
            rows = [
                r for r in rows
                if (getattr(r, col_name) in val if many else getattr(r, col_name) == val)
            ]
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
        telegram_service_key="telegram-secret-key-for-tests-only",
        voice_service_key="voice-secret-key-for-tests-only",
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    return app, TestClient(app)


def auth_headers(app, user: User) -> dict[str, str]:
    class _Req:
        def __init__(self, target_app):
            self.app = target_app

    return {"Authorization": f"Bearer {issue(_Req(app), user)}"}


def test_incidents_include_affected_bookings_and_deny_learners() -> None:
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
    car = Vehicle(id=str(uuid4()), label="Car 7", vehicle_class="car", status="garage")
    stranded = Booking(
        id=str(uuid4()),
        learner_id=learner.learner_id,
        instructor_id=str(uuid4()),
        vehicle_id=car.id,
        starts_at=datetime.now(IST) + timedelta(hours=2),
        ends_at=datetime.now(IST) + timedelta(hours=2, minutes=45),
        status="needs_reassignment",
        version=2,
    )
    incident = Entry(
        id=str(uuid4()),
        kind="incident",
        vehicle_id=car.id,
        author=desk.id,
        data={"reason": "Flat tyre", "status": "open"},
    )
    for obj in (desk, learner, car, stranded, incident):
        db.add(obj)
    db.commit()

    assert (
        client.get("/api/v1/incidents", headers=auth_headers(app, learner)).status_code
        == 403
    )

    res = client.get("/api/v1/incidents", headers=auth_headers(app, desk))
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 1
    assert len(items[0]["affected_bookings"]) == 1
    assert items[0]["affected_bookings"][0]["id"] == stranded.id


def test_notifications_scoping_and_telegram_claim_ack_flow() -> None:
    db = InMemorySession()
    app, client = make_app_and_client(db)

    learner_a = User(
        id=str(uuid4()),
        email="a@firstgear.test",
        name="A",
        password_hash=passwords.hash("pass-a-12345"),
        role="learner",
        active=True,
        learner_id=str(uuid4()),
    )
    learner_b = User(
        id=str(uuid4()),
        email="b@firstgear.test",
        name="B",
        password_hash=passwords.hash("pass-b-12345"),
        role="learner",
        active=True,
        learner_id=str(uuid4()),
    )
    notice = Notice(
        id=str(uuid4()),
        learner_id=learner_a.learner_id,
        dedupe="booking:1:1:scheduled",
        message="Your lesson is booked.",
        status="pending",
    )
    # Only learners with a linked chat are leased to the worker.
    link = Link(channel="telegram", external="4242", user_id=learner_a.id)
    for obj in (learner_a, learner_b, notice, link):
        db.add(obj)
    db.commit()

    # Learner B cannot read or mark A's notification
    assert (
        client.get("/api/v1/notifications", headers=auth_headers(app, learner_b)).json()[
            "items"
        ]
        == []
    )
    assert (
        client.post(
            f"/api/v1/notifications/{notice.id}/read",
            headers=auth_headers(app, learner_b),
        ).status_code
        == 403
    )

    # Voice key denied; missing key denied
    assert client.post("/api/v1/agent/notifications/claim", json={}).status_code == 401
    assert (
        client.post(
            "/api/v1/agent/notifications/claim",
            json={},
            headers={"X-Agent-Key": "voice-secret-key-for-tests-only"},
        ).status_code
        == 403
    )

    tg_hdr = {"X-Agent-Key": "telegram-secret-key-for-tests-only"}
    claimed = client.post(
        "/api/v1/agent/notifications/claim",
        json={"limit": 10, "lease_seconds": 60},
        headers=tg_hdr,
    )
    assert claimed.status_code == 200
    assert [n["id"] for n in claimed.json()["items"]] == [notice.id]
    assert notice.status == "leased"

    # Transient failure releases back to pending
    nack = client.post(
        f"/api/v1/agent/notifications/{notice.id}/ack",
        json={"delivered": False, "error": "timeout"},
        headers=tg_hdr,
    )
    assert nack.status_code == 200
    assert notice.status == "pending"

    # Expired lease can be re-claimed; delivered=True finalizes
    t0 = datetime.now(IST)
    assert len(claim_notifications(db, clock_now=t0, lease_seconds=30)) == 1
    assert claim_notifications(db, clock_now=t0 + timedelta(seconds=10)) == []
    assert len(claim_notifications(db, clock_now=t0 + timedelta(seconds=31))) == 1

    ack = client.post(
        f"/api/v1/agent/notifications/{notice.id}/ack",
        json={"delivered": True},
        headers=tg_hdr,
    )
    assert ack.status_code == 200
    assert notice.status == "delivered"


def test_reminder_job_is_idempotent_within_horizon() -> None:
    db = InMemorySession()
    base = datetime.now(IST)
    due = Booking(
        id=str(uuid4()),
        learner_id=str(uuid4()),
        instructor_id=str(uuid4()),
        vehicle_id=str(uuid4()),
        starts_at=base + timedelta(hours=6),
        ends_at=base + timedelta(hours=6, minutes=45),
        status="scheduled",
        version=1,
    )
    far = Booking(
        id=str(uuid4()),
        learner_id=str(uuid4()),
        instructor_id=str(uuid4()),
        vehicle_id=str(uuid4()),
        starts_at=base + timedelta(hours=30),
        ends_at=base + timedelta(hours=30, minutes=45),
        status="scheduled",
        version=1,
    )
    cancelled = Booking(
        id=str(uuid4()),
        learner_id=str(uuid4()),
        instructor_id=str(uuid4()),
        vehicle_id=str(uuid4()),
        starts_at=base + timedelta(hours=4),
        ends_at=base + timedelta(hours=4, minutes=45),
        status="cancelled",
        version=2,
    )
    for b in (due, far, cancelled):
        db.add(b)
    db.commit()

    assert enqueue_lesson_reminders(db, horizon_hours=24, clock_now=base) == 1
    assert enqueue_lesson_reminders(db, horizon_hours=24, clock_now=base) == 0
    assert len(db.tables[Notice]) == 1
