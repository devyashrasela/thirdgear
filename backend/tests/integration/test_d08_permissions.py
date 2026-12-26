from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import (
    Booking,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    Revoked,
    User,
    Vehicle,
)
from app.scripts.seed import seed_demo_data
from app.security import passwords


class ListResult(list):
    def all(self) -> list[object]:
        return list(self)


class InMemorySession:
    """Minimal session double for D08 role-permission matrix and seed checks."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
            Enquiry: {},
            Enrollment: {},
            Instructor: {},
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
            setattr(obj, "created_at", datetime.now(timezone.utc))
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

    def _matches(self, row: object, criteria: tuple[object, ...]) -> bool:
        for criterion in criteria:
            if not hasattr(criterion, "left") or not hasattr(criterion, "right"):
                continue
            col_name = criterion.left.name
            val = criterion.right.value
            if getattr(row, col_name) != val:
                return False
        return True

    def _match(self, stmt: object) -> list[object]:
        self.flush()
        model = stmt.column_descriptions[0]["entity"]
        rows = list(self.tables.get(model, {}).values())
        criteria = getattr(stmt, "_where_criteria", ())
        return [r for r in rows if self._matches(r, criteria)]

    def scalar(self, stmt: object) -> object | None:
        rows = self._match(stmt)
        return rows[0] if rows else None

    def scalars(self, stmt: object) -> ListResult:
        return ListResult(self._match(stmt))

    def execute(self, stmt: object, _params: object = None) -> list[object]:
        self.flush()
        return []


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_seed_demo_data_is_idempotent_and_seeds_expected_counts():
    db = InMemorySession()
    settings = Settings(
        database_url=None,
        seed_admin_email="owner@firstgear.test",
        seed_admin_password="owner-pass-1234",
    )
    seed_demo_data(db, settings)
    seed_demo_data(db, settings)
    db.commit()

    assert len(db.tables[Course]) == 4
    assert len(db.tables[Vehicle]) == 18
    assert len(db.tables[Instructor]) == 10
    assert len(db.tables[Learner]) == 1
    assert len(db.tables[User]) == 1


def test_role_permission_matrix_enforces_boundaries():
    db = InMemorySession()
    learner = Learner(id=str(uuid4()), name="Aarav", phone="+919820011223")
    db.add(learner)
    accounts = {
        "owner": User(
            id=str(uuid4()),
            email="owner@firstgear.test",
            name="Owner",
            password_hash=passwords.hash("owner-pass-1234"),
            role="owner",
        ),
        "receptionist": User(
            id=str(uuid4()),
            email="desk@firstgear.test",
            name="Desk",
            password_hash=passwords.hash("desk-pass-1234"),
            role="receptionist",
        ),
        "instructor": User(
            id=str(uuid4()),
            email="inst@firstgear.test",
            name="Instructor",
            password_hash=passwords.hash("inst-pass-1234"),
            role="instructor",
        ),
        "learner": User(
            id=str(uuid4()),
            email="learner@firstgear.test",
            name="Learner",
            password_hash=passwords.hash("learner-pass-1234"),
            role="learner",
            learner_id=learner.id,
        ),
        "parent": User(
            id=str(uuid4()),
            email="parent@firstgear.test",
            name="Parent",
            password_hash=passwords.hash("parent-pass-1234"),
            role="parent",
            learner_id=learner.id,
        ),
    }
    for acc in accounts.values():
        db.add(acc)
    db.commit()

    settings = Settings(
        database_url=None,
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db

    with TestClient(app) as client:
        tokens = {
            "owner": login_headers(client, "owner@firstgear.test", "owner-pass-1234"),
            "receptionist": login_headers(client, "desk@firstgear.test", "desk-pass-1234"),
            "instructor": login_headers(client, "inst@firstgear.test", "inst-pass-1234"),
            "learner": login_headers(client, "learner@firstgear.test", "learner-pass-1234"),
            "parent": login_headers(client, "parent@firstgear.test", "parent-pass-1234"),
        }

        # Unauthenticated cannot access protected endpoints
        assert client.get("/api/v1/users").status_code == 401
        assert client.get("/api/v1/learners").status_code == 401

        # Owner-only endpoints
        assert client.get("/api/v1/users", headers=tokens["owner"]).status_code == 200
        assert client.get("/api/v1/reports/summary", headers=tokens["owner"]).status_code == 200
        for denied in ("receptionist", "instructor", "learner", "parent"):
            assert client.get("/api/v1/users", headers=tokens[denied]).status_code == 403
            assert client.get("/api/v1/reports/summary", headers=tokens[denied]).status_code == 403

        # Office-only endpoints
        for allowed in ("owner", "receptionist"):
            assert client.get("/api/v1/learners", headers=tokens[allowed]).status_code == 200
            assert client.get("/api/v1/enquiries", headers=tokens[allowed]).status_code == 200
        # Instructors get a names-only lookup; see test_instructor_learner_lookup.
        for denied in ("learner", "parent"):
            assert client.get("/api/v1/learners", headers=tokens[denied]).status_code == 403
            assert client.get("/api/v1/enquiries", headers=tokens[denied]).status_code == 403

        # Learner-only endpoints
        assert client.get("/api/v1/me/profile", headers=tokens["learner"]).status_code == 200
        assert client.get("/api/v1/me/billing", headers=tokens["learner"]).status_code == 200
        for denied in ("owner", "receptionist", "instructor", "parent"):
            assert client.get("/api/v1/me/profile", headers=tokens[denied]).status_code == 403
            assert client.get("/api/v1/me/billing", headers=tokens[denied]).status_code == 403

        # Parent can read linked learner progress, but not billing or staff endpoints
        assert (
            client.get(
                f"/api/v1/learners/{learner.id}/progress", headers=tokens["parent"]
            ).status_code
            == 200
        )
