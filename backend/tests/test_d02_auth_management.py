from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import Course, Enrollment, Entry, Learner, Revoked, User
from app.scripts.seed import DEFAULT_COURSES, seed_catalogue
from app.security import passwords


class InMemorySession:
    """Minimal session double for D02 auth, role, course, and learner unit tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Learner: {},
            Course: {},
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
            if obj.pickup is None:
                obj.pickup = ""
            if obj.documents is None:
                obj.documents = {}
            if obj.licence_holder is None:
                obj.licence_holder = False
        self.pending.append(obj)

    def flush(self) -> None:
        for obj in self.pending:
            self.tables.setdefault(type(obj), {})[getattr(obj, "id")] = obj
        self.pending.clear()

    def commit(self) -> None:
        self.flush()

    def get(self, model: type, identifier: str, **_kwargs: object) -> object | None:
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
        return rows

    def scalar(self, stmt: object) -> object | None:
        rows = self._match(stmt)
        return rows[0] if rows else None

    def scalars(self, stmt: object) -> list[object]:
        return self._match(stmt)


def make_client(db: InMemorySession) -> TestClient:
    settings = Settings(
        database_url=None,
        jwt_secret="test-jwt-secret-that-is-at-least-32-chars",
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def seed_users(db: InMemorySession) -> dict[str, User]:
    learner = Learner(
        id=str(uuid4()),
        name="Aarav Kulkarni",
        phone="+919820011223",
        pickup="Kothrud, Pune",
        documents={},
        licence_holder=False,
    )
    db.add(learner)
    owner = User(
        id=str(uuid4()),
        email="owner@firstgear.test",
        name="Owner",
        password_hash=passwords.hash("owner-pass-1234"),
        role="owner",
        active=True,
    )
    receptionist = User(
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
    for u in (owner, receptionist, learner_user):
        db.add(u)
    db.commit()
    return {"owner": owner, "receptionist": receptionist, "learner": learner_user}


def login_headers(client: TestClient, email: str, password: str) -> dict[str, str]:
    res = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_last_owner_cannot_be_disabled_or_demoted():
    db = InMemorySession()
    owner = seed_users(db)["owner"]
    with make_client(db) as client:
        headers = login_headers(client, owner.email, "owner-pass-1234")
        path = f"/api/v1/users/{owner.id}"
        for change in ({"active": False}, {"role": "receptionist"}):
            response = client.patch(path, headers=headers, json=change)
            assert response.status_code == 409
            assert response.json()["error"]["code"] == "LAST_OWNER"
        assert owner.active and owner.role == "owner"
        db.add(User(name="Second owner", email="second@example.test", role="owner", active=True))
        response = client.patch(path, headers=headers, json={"active": False})
        assert response.status_code == 200
        assert owner.active is False


def test_licence_course_fee_covers_government_charge():
    db = InMemorySession()
    owner = seed_users(db)["owner"]
    with make_client(db) as client:
        headers = login_headers(client, owner.email, "owner-pass-1234")
        payload = {
            "name": "Car + Licence",
            "fee_paise": 50_000,
            "vehicle_class": "car",
            "lessons": 20,
            "lesson_minutes": 45,
        }
        response = client.post("/api/v1/courses", json=payload, headers=headers)
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "COURSE_FEE_TOO_LOW"
        response = client.post("/api/v1/courses", json={**payload, "fee_paise": 100_000}, headers=headers)
        assert response.status_code == 201
        path = f"/api/v1/courses/{response.json()['id']}"
        assert client.patch(path, json={"fee_paise": 99_999}, headers=headers).status_code == 422


def test_acknowledgement_requires_name_and_records_it_once():
    db = InMemorySession()
    learner = seed_users(db)["learner"]
    course = Course(
        name="Car Learner",
        fee_paise=750_000,
        lessons=20,
        lesson_minutes=45,
        vehicle_class="car",
        description="",
    )
    db.add(course)
    db.commit()
    enrollment = Enrollment(learner_id=learner.learner_id, course_id=course.id, credits=2)
    db.add(enrollment)
    db.commit()
    with make_client(db) as client:
        headers = login_headers(client, learner.email, "learner-pass-1234")
        path = f"/api/v1/enrollments/{enrollment.id}/acknowledge"
        assert client.post(path, headers=headers).status_code == 422
        assert client.post(path, headers=headers, json={"name": " "}).status_code == 422
        assert enrollment.signed_at is None
        for _ in range(2):
            assert client.post(path, headers=headers, json={"name": " Aarav "}).status_code == 200
    signatures = list(db.tables[Entry].values())
    assert len(signatures) == 1
    assert signatures[0].data["signed_name"] == "Aarav"


def test_login_me_and_logout_revokes_token():
    db = InMemorySession()
    seed_users(db)
    with make_client(db) as client:
        headers = login_headers(client, "owner@firstgear.test", "owner-pass-1234")
        me = client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["role"] == "owner"
        assert "password_hash" not in me.json()

        out = client.post("/api/v1/auth/logout", headers=headers)
        assert out.status_code == 200

        after = client.get("/api/v1/auth/me", headers=headers)
        assert after.status_code == 401
        assert after.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_roles_deny_unauthorized_staff_and_learner_actions():
    db = InMemorySession()
    users = seed_users(db)
    with make_client(db) as client:
        desk = login_headers(client, "desk@firstgear.test", "desk-pass-1234")
        learner = login_headers(client, "aarav@firstgear.test", "learner-pass-1234")

        assert client.get("/api/v1/users", headers=desk).status_code == 403
        assert (
            client.patch(
                f"/api/v1/users/{users['learner'].id}",
                json={"active": False},
                headers=desk,
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/courses",
                json={
                    "name": "Highway",
                    "fee_paise": 200000,
                    "lesson_minutes": 60,
                    "lessons": 2,
                    "vehicle_class": "car",
                    "description": "Highway practice",
                },
                headers=desk,
            ).status_code
            == 403
        )
        assert client.get("/api/v1/learners", headers=learner).status_code == 403


def test_owner_provisions_users_courses_and_office_manages_learners():
    db = InMemorySession()
    seed_users(db)
    seed_catalogue(db)
    seed_catalogue(db)
    db.commit()
    assert len(db.tables[Course]) == len(DEFAULT_COURSES)

    with make_client(db) as client:
        owner = login_headers(client, "owner@firstgear.test", "owner-pass-1234")
        desk = login_headers(client, "desk@firstgear.test", "desk-pass-1234")
        learner_auth = login_headers(client, "aarav@firstgear.test", "learner-pass-1234")

        courses_res = client.get("/api/v1/courses")
        assert courses_res.status_code == 200
        assert courses_res.json()["total"] == 4

        created_course = client.post(
            "/api/v1/courses",
            json={
                "name": "Night Driving",
                "fee_paise": 150000,
                "lesson_minutes": 45,
                "lessons": 3,
                "vehicle_class": "car",
                "description": "Evening and night practice",
            },
            headers=owner,
        )
        assert created_course.status_code == 201
        course_id = created_course.json()["id"]

        patched_course = client.patch(
            f"/api/v1/courses/{course_id}",
            json={"fee_paise": 160000},
            headers=owner,
        )
        assert patched_course.status_code == 200
        assert patched_course.json()["fee_paise"] == 160000

        created_learner = client.post(
            "/api/v1/learners",
            json={
                "name": "Meera Joshi",
                "phone": "+919820099887",
                "pickup": "Baner, Pune",
                "licence_holder": False,
            },
            headers=desk,
        )
        assert created_learner.status_code == 201
        learner_id = created_learner.json()["id"]

        fetched = client.get(f"/api/v1/learners/{learner_id}", headers=desk)
        assert fetched.status_code == 200
        assert fetched.json()["name"] == "Meera Joshi"

        patched = client.patch(
            f"/api/v1/learners/{learner_id}",
            json={"licence_holder": True},
            headers=desk,
        )
        assert patched.status_code == 200
        assert patched.json()["licence_holder"] is True

        created_user = client.post(
            "/api/v1/users",
            json={
                "email": "meera@firstgear.test",
                "name": "Meera Joshi",
                "role": "learner",
                "learner_id": learner_id,
                "password": "meera-pass-1234",
            },
            headers=owner,
        )
        assert created_user.status_code == 201
        user_id = created_user.json()["id"]

        deactivated = client.patch(
            f"/api/v1/users/{user_id}",
            json={"active": False},
            headers=owner,
        )
        assert deactivated.status_code == 200
        assert deactivated.json()["active"] is False

        profile = client.get("/api/v1/me/profile", headers=learner_auth)
        assert profile.status_code == 200
        assert profile.json()["name"] == "Aarav Kulkarni"
