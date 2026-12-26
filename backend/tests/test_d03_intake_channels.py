from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Action,
    Booking,
    Code,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Learner,
    Link,
    Revoked,
    User,
)
from app.scripts.seed import seed_catalogue
from app.security import passwords


class ListResult(list):
    def all(self) -> list[object]:
        return list(self)


class InMemorySession:
    """Minimal session double for D03 intake, enrollment, and channel tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
            Enquiry: {},
            Enrollment: {},
            Entry: {},
            Action: {},
            Code: {},
            Link: {},
            Booking: {},
            Revoked: {},
        }
        self.pending: list[object] = []

    def add(self, obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", str(uuid4()))
        if getattr(obj, "created_at", None) is None:
            setattr(obj, "created_at", datetime.now(timezone.utc))
        if isinstance(obj, User) and obj.active is None:
            obj.active = True
        if isinstance(obj, Learner):
            obj.pickup = obj.pickup or ""
            obj.documents = obj.documents or {}
            if obj.licence_holder is None:
                obj.licence_holder = False
        if isinstance(obj, Enquiry):
            obj.stage = obj.stage or "new"
            obj.notes = obj.notes or ""
        self.pending.append(obj)

    def delete(self, obj: object) -> None:
        self.flush()
        self.tables.get(type(obj), {}).pop(getattr(obj, "id"), None)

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

    def _matches(self, row: object, criteria: tuple[object, ...]) -> bool:
        for criterion in criteria:
            col_name = criterion.left.name
            val = criterion.right.value
            op_name = getattr(criterion.operator, "__name__", "")
            row_val = getattr(row, col_name)
            if op_name == "gt":
                if not (row_val > val):
                    return False
            elif op_name == "in_op":
                if row_val not in val:
                    return False
            else:
                if row_val != val:
                    return False
        return True

    def _match(self, stmt: object) -> list[object]:
        self.flush()
        model = stmt.column_descriptions[0]["entity"]
        rows = list(self.tables.get(model, {}).values())
        criteria = getattr(stmt, "_where_criteria", ())
        return [r for r in rows if self._matches(r, criteria)]

    def scalar(self, stmt: object) -> object | None:
        self.flush()
        entity = stmt.column_descriptions[0]["entity"]
        if entity is None:
            criteria = getattr(stmt, "_where_criteria", ())
            rows = [
                r
                for r in self.tables[Booking].values()
                if self._matches(r, criteria)
            ]
            return len(rows)
        rows = self._match(stmt)
        return rows[0] if rows else None

    def scalars(self, stmt: object) -> ListResult:
        return ListResult(self._match(stmt))

    def execute(self, stmt: object, _params: object = None) -> list[tuple[object, ...]]:
        self.flush()
        if not hasattr(stmt, "column_descriptions"):
            return []
        entities = [d["entity"] for d in stmt.column_descriptions]
        if entities == [Enquiry, Learner, Course]:
            results = []
            for enq in self.tables[Enquiry].values():
                learner = self.tables[Learner].get(enq.learner_id)
                course = self.tables[Course].get(enq.course_id)
                if learner and course:
                    results.append((enq, learner, course))
            return results
        return []


def make_client(db: InMemorySession) -> TestClient:
    settings = Settings(
        database_url=None,
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
        voice_service_key="voice-secret-key",
        telegram_service_key="telegram-secret-key",
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def seed_env(db: InMemorySession) -> tuple[str, str]:
    seed_catalogue(db)
    learner = Learner(
        id=str(uuid4()),
        name="Aarav Kulkarni",
        phone="+919820011223",
        pickup="Kothrud, Pune",
        documents={},
        licence_holder=False,
    )
    db.add(learner)
    desk = User(
        id=str(uuid4()),
        email="desk@firstgear.test",
        name="Reception",
        password_hash=passwords.hash("desk-pass-1234"),
        role="receptionist",
        active=True,
    )
    learner_user = User(
        id=str(uuid4()),
        email="aarav@firstgear.test",
        name="Aarav",
        password_hash=passwords.hash("learner-pass-1234"),
        role="learner",
        learner_id=learner.id,
        active=True,
    )
    db.add(desk)
    db.add(learner_user)
    db.commit()
    course_id = next(iter(db.tables[Course].values())).id
    return course_id, learner.id


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_enquiry_assistance_follow_up_and_idempotent_conversion():
    db = InMemorySession()
    course_id, _ = seed_env(db)
    with make_client(db) as client:
        lead_payload = {
            "name": "Riya Deshmukh",
            "phone": "+919820055443",
            "course_id": course_id,
            "pickup": "Deccan, Pune",
            "notes": "Morning batch",
            "source": "phone",
            "consent": True,
        }
        headers = {"X-Agent-Key": "voice-secret-key", "Idempotency-Key": "call-1"}
        first = client.post("/api/v1/enquiries", json=lead_payload, headers=headers)
        replay = client.post("/api/v1/enquiries", json=lead_payload, headers=headers)
        assert first.status_code == 201
        assert replay.status_code == 201
        assert first.json()["id"] == replay.json()["id"]
        assert len(db.tables[Enquiry]) == 1

        assist = client.post(
            "/api/v1/assistance",
            json={"contact": "+919820055443", "reason": "Callback requested", "consent": True},
            headers={"X-Agent-Key": "voice-secret-key", "Idempotency-Key": "assist-1"},
        )
        assert assist.status_code == 201
        assert assist.json()["status"] == "queued"

        desk = login_headers(client, "desk@firstgear.test", "desk-pass-1234")
        enq_id = first.json()["id"]
        assert client.get(f"/api/v1/enquiries/{enq_id}", headers=desk).status_code == 200
        patched = client.patch(
            f"/api/v1/enquiries/{enq_id}",
            json={"stage": "contacted", "notes": "Spoke on phone"},
            headers=desk,
        )
        assert patched.status_code == 200
        assert patched.json()["stage"] == "contacted"

        conv1 = client.post(f"/api/v1/enquiries/{enq_id}/convert", headers=desk)
        conv2 = client.post(f"/api/v1/enquiries/{enq_id}/convert", headers=desk)
        assert conv1.status_code == 200
        assert conv1.json()["id"] == conv2.json()["id"]
        assert conv1.json()["learner_id"] == conv2.json()["learner_id"]

        en_id = conv1.json()["id"]
        detail = client.get(f"/api/v1/enrollments/{en_id}", headers=desk)
        assert detail.status_code == 200
        assert detail.json()["remaining"] == detail.json()["credits"]


def test_channel_verification_and_unverified_caller_denial():
    db = InMemorySession()
    seed_env(db)
    with make_client(db) as client:
        unverified_session = client.post(
            "/api/v1/agent/session",
            json={"external": "tg_999"},
            headers={"X-Agent-Key": "telegram-secret-key"},
        )
        assert unverified_session.status_code == 401
        assert unverified_session.json()["error"]["code"] == "LINK_REQUIRED"
        assert client.get("/api/v1/me/billing").status_code == 401

        learner = login_headers(client, "aarav@firstgear.test", "learner-pass-1234")
        code_res = client.post(
            "/api/v1/me/link-codes",
            json={"channel": "telegram"},
            headers=learner,
        )
        assert code_res.status_code == 200
        code = code_res.json()["code"]

        linked = client.post(
            "/api/v1/agent/link",
            json={"external": "tg_123", "code": code},
            headers={"X-Agent-Key": "telegram-secret-key"},
        )
        assert linked.status_code == 200
        bot_token = linked.json()["access_token"]

        channels = client.get("/api/v1/me/channels", headers=learner)
        assert channels.status_code == 200
        assert len(channels.json()["items"]) == 1

        billing = client.get(
            "/api/v1/me/billing",
            headers={"Authorization": f"Bearer {bot_token}"},
        )
        assert billing.status_code == 200

        removed = client.delete(
            "/api/v1/agent/link",
            params={"external": "tg_123"},
            headers={"X-Agent-Key": "telegram-secret-key"},
        )
        assert removed.status_code == 200
        after_unlink = client.get(
            "/api/v1/me/billing",
            headers={"Authorization": f"Bearer {bot_token}"},
        )
        assert after_unlink.status_code == 401
        assert after_unlink.json()["error"]["code"] == "LINK_EXPIRED"
