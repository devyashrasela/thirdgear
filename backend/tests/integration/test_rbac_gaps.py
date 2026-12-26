"""Role changes must not widen what an existing account or channel token can reach."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import Instructor, Learner, Link, User
from app.security import issue, passwords
from tests.integration.test_d08_permissions import InMemorySession, login_headers

PASSWORD = "test-pass-1234"


def _user(db: InMemorySession, role: str, **fields: object) -> User:
    user = User(
        id=str(uuid4()),
        email=f"{uuid4().hex}@firstgear.test",
        name=role,
        password_hash=passwords.hash(PASSWORD),
        role=role,
        **fields,
    )
    db.add(user)
    db.commit()
    return user


def _client(db: InMemorySession) -> TestClient:
    app = create_app(
        Settings(database_url=None, jwt_secret="test-jwt-secret-that-is-at-least-32-chars")
    )
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def test_learner_role_requires_a_profile_and_unlinked_accounts_read_nothing() -> None:
    db = InMemorySession()
    owner = _user(db, "owner")
    staff = _user(db, "receptionist")
    orphan = _user(db, "learner")
    with _client(db) as client:
        owner_hdr = login_headers(client, owner.email, PASSWORD)
        url = f"/api/v1/users/{staff.id}"
        assert client.patch(url, json={"role": "learner"}, headers=owner_hdr).status_code == 422
        assert staff.role == "receptionist"

        orphan_hdr = login_headers(client, orphan.email, PASSWORD)
        for path in ("billing", "licence", "enrollments"):
            assert client.get(f"/api/v1/me/{path}", headers=orphan_hdr).status_code == 403


def test_channel_token_stops_working_after_promotion() -> None:
    db = InMemorySession()
    profile = Learner(id=str(uuid4()), name="Aarav", phone="+919820011223")
    db.add(profile)
    user = _user(db, "learner", learner_id=profile.id)
    link = Link(id=str(uuid4()), channel="telegram", external="1", user_id=user.id)
    db.add(link)
    db.commit()
    with _client(db) as client:
        request = type("Request", (), {"app": client.app})()
        token = issue(request, user, link=link.id, channel="telegram")
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/v1/me/profile", headers=headers).status_code == 200
        user.role = "owner"
        assert client.get("/api/v1/users", headers=headers).status_code == 403


def test_new_instructor_login_is_linked_to_one_profile() -> None:
    db = InMemorySession()
    owner = _user(db, "owner")
    profile = Instructor(id=str(uuid4()), name="Priya")
    db.add(profile)
    db.commit()
    body = {
        "name": "Priya",
        "email": "priya@firstgear.test",
        "password": PASSWORD,
        "role": "instructor",
        "instructor_id": profile.id,
    }
    with _client(db) as client:
        owner_hdr = login_headers(client, owner.email, PASSWORD)
        created = client.post("/api/v1/users", json=body, headers=owner_hdr)
        assert created.status_code == 201
        assert profile.user_id == created.json()["id"]

        second = {**body, "email": "other@firstgear.test"}
        assert client.post("/api/v1/users", json=second, headers=owner_hdr).status_code == 409

        url = f"/api/v1/users/{profile.user_id}"
        assert client.patch(url, json={"role": "receptionist"}, headers=owner_hdr).status_code == 200
        assert profile.user_id is None
