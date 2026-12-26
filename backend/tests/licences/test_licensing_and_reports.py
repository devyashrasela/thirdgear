from datetime import date, datetime, time, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.settings import Settings
from app.db.session import get_session
from app.main import create_app
from app.models import Booking, Entry, Instructor, Revoked, User
from app.modules.licences.rules import compute_licence_dates, expiry_alert_level
from app.modules.operational_reports.service import operational_metrics
from app.modules.scheduling.rules import IST
from app.security import issue, passwords


class InMemorySession:
    """Minimal session double for B07 licensing, quiz, review, and pay tests."""

    def __init__(self) -> None:
        self.tables: dict[type, dict[str, object]] = {
            User: {},
            Instructor: {},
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
            col_name = criterion.left.name
            val = criterion.right.value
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


def test_licence_dates_and_expiry_thresholds() -> None:
    # Month-end clamping: Aug 31 + 6 months -> Feb 28 (non-leap year)
    dates = compute_licence_dates(date(2026, 8, 31))
    assert dates["eligible_on"] == date(2026, 9, 30)
    assert dates["expires_on"] == date(2027, 2, 28)

    with pytest.raises(ValueError, match="after issue date"):
        compute_licence_dates(date(2026, 8, 31), expires_on=date(2026, 8, 31))

    today = date(2026, 12, 26)
    assert expiry_alert_level(today - timedelta(days=1), today=today) == "expired"
    assert expiry_alert_level(today + timedelta(days=1), today=today) == "1d"
    assert expiry_alert_level(today + timedelta(days=7), today=today) == "7d"
    assert expiry_alert_level(today + timedelta(days=30), today=today) == "30d"
    assert expiry_alert_level(today + timedelta(days=31), today=today) is None


def test_expiring_licences_quizzes_reviews_and_instructor_pay() -> None:
    db = InMemorySession()
    app, client = make_app_and_client(db)

    owner = User(
        id=str(uuid4()),
        email="owner@firstgear.test",
        name="Owner",
        password_hash=passwords.hash("owner-pass-1234"),
        role="owner",
        active=True,
    )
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
    other_learner = User(
        id=str(uuid4()),
        email="other@firstgear.test",
        name="Diya",
        password_hash=passwords.hash("other-pass-1234"),
        role="learner",
        active=True,
        learner_id=str(uuid4()),
    )
    today = datetime.now(IST).date()
    expiring_soon = Entry(
        id=str(uuid4()),
        kind="licence",
        learner_id=learner.learner_id,
        author=desk.id,
        data={"expires_on": str(today + timedelta(days=5)), "stage": "learner_licence"},
    )
    far_licence = Entry(
        id=str(uuid4()),
        kind="licence",
        learner_id=other_learner.learner_id,
        author=desk.id,
        data={"expires_on": str(today + timedelta(days=90)), "stage": "learner_licence"},
    )
    quiz_a = Entry(
        id=str(uuid4()),
        kind="quiz",
        learner_id=learner.learner_id,
        author=learner.id,
        data={"score": 4, "total": 4, "ready": True},
    )
    quiz_b = Entry(
        id=str(uuid4()),
        kind="quiz",
        learner_id=other_learner.learner_id,
        author=other_learner.id,
        data={"score": 2, "total": 4, "ready": False},
    )
    inst = Instructor(id=str(uuid4()), name="Rohan Deshmukh", qualification="both")
    lesson = Booking(
        id=str(uuid4()),
        learner_id=learner.learner_id,
        instructor_id=inst.id,
        vehicle_id=str(uuid4()),
        starts_at=datetime.combine(today, time(7, 0), tzinfo=IST),
        ends_at=datetime.combine(today, time(7, 45), tzinfo=IST),
        status="complete",
        version=2,
    )
    for obj in (
        owner,
        desk,
        learner,
        other_learner,
        expiring_soon,
        far_licence,
        quiz_a,
        quiz_b,
        inst,
        lesson,
    ):
        db.add(obj)
    db.commit()

    # Expiring licences flagged and denied to learners
    assert (
        client.get("/api/v1/licences/expiring", headers=auth_headers(app, learner)).status_code
        == 403
    )
    exp = client.get("/api/v1/licences/expiring", headers=auth_headers(app, desk))
    assert exp.status_code == 200
    assert len(exp.json()["items"]) == 1
    assert exp.json()["items"][0]["alert_level"] == "7d"

    # Quiz attempts scoped to learner
    attempts = client.get("/api/v1/me/quiz-attempts", headers=auth_headers(app, learner))
    assert attempts.status_code == 200
    assert [row["id"] for row in attempts.json()["items"]] == [quiz_a.id]

    db.add(
        Entry(
            kind="licence",
            learner_id=learner.learner_id,
            author=desk.id,
            data={"stage": "passed"},
        )
    )

    # Reviews allowed for learner, denied for desk
    assert (
        client.post(
            "/api/v1/me/reviews",
            json={"rating": 5, "comment": "Great"},
            headers=auth_headers(app, desk),
        ).status_code
        == 403
    )
    rev = client.post(
        "/api/v1/me/reviews",
        json={"rating": 5, "comment": "Clear coaching"},
        headers=auth_headers(app, learner),
    )
    assert rev.status_code == 201
    assert rev.json()["data"]["rating"] == 5

    # Instructor pay owner-only; 45 min @ 30000 paise/hr = 22500 paise
    assert (
        client.get(
            "/api/v1/reports/instructor-pay",
            headers=auth_headers(app, desk),
        ).status_code
        == 403
    )
    pay = client.get(
        "/api/v1/reports/instructor-pay",
        params={
            "start": str(today),
            "end": str(today + timedelta(days=1)),
            "hourly_rate_paise": 30000,
        },
        headers=auth_headers(app, owner),
    )
    assert pay.status_code == 200
    assert pay.json()["total_earnings_paise"] == 22500
    assert pay.json()["items"][0]["taught_minutes"] == 45

    # Operational metrics return None for zero denominator
    metrics = operational_metrics(db, start=today, end=today + timedelta(days=1))
    assert metrics["completed_lessons"] == 1
    assert metrics["first_pass_rate"] is None
