"""Instructors look learners up read-only; contact, money and documents stay with the office."""

from datetime import datetime, timezone
from uuid import uuid4

from app.models import Booking, Course, Enrollment, Learner
from tests.integration.test_d08_permissions import InMemorySession, login_headers
from tests.integration.test_rbac_gaps import PASSWORD, _client, _user


def test_instructor_gets_reduced_learner_data_only() -> None:
    db = InMemorySession()
    instructor = _user(db, "instructor")
    owner = _user(db, "owner")
    learner = Learner(
        id=str(uuid4()), name="Aarav", phone="+919820011223", pickup="12 Hill Road",
        documents={"identity": True}, licence_holder=False,
    )
    course = Course(id=str(uuid4()), name="Car basics", fee_paise=500000, lessons=10)
    enrollment = Enrollment(
        id=str(uuid4()), learner_id=learner.id, course_id=course.id, credits=10
    )
    at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for row in (learner, course, enrollment):
        db.add(row)
    for status, kind in (("complete", "lesson"), ("complete", "extra"), ("scheduled", "lesson")):
        db.add(
            Booking(
                learner_id=learner.id, enrollment_id=enrollment.id, status=status,
                kind=kind, starts_at=at, ends_at=at,
            )
        )
    db.commit()
    base = f"/api/v1/learners/{learner.id}"
    with _client(db) as client:
        hdr = login_headers(client, instructor.email, PASSWORD)
        listed = client.get("/api/v1/learners", headers=hdr)
        assert listed.json() == {"items": [{"id": learner.id, "name": "Aarav"}]}
        assert client.get(base, headers=hdr).json() == {
            "id": learner.id,
            "name": "Aarav",
            "courses": [
                {"id": enrollment.id, "course": "Car basics", "lessons": 10, "completed": 1}
            ],
        }
        assert client.get(f"{base}/progress", headers=hdr).status_code == 200

        for path in (
            f"{base}/billing", f"{base}/invoices", f"{base}/files", f"{base}/files/x",
            "/api/v1/enrollments",
        ):
            assert client.get(path, headers=hdr).status_code == 403, path
        for method, path, body in (
            ("post", "/api/v1/learners", {"name": "New", "phone": "+919820099999"}),
            ("patch", base, {"pickup": "Elsewhere"}),
            ("put", f"{base}/documents/identity", None),
            ("post", f"{base}/account", {"email": "a@firstgear.test", "password": PASSWORD}),
            ("post", f"{base}/enrol", {"course_id": course.id}),
            (
                "post", f"{base}/parents",
                {"name": "Parent", "email": "p@firstgear.test", "password": PASSWORD},
            ),
        ):
            res = client.request(method, path, json=body, headers=hdr)
            assert res.status_code == 403, (path, res.text)

        office_hdr = login_headers(client, owner.email, PASSWORD)
        assert client.get(base, headers=office_hdr).json()["pickup"] == "12 Hill Road"
        assert client.get("/api/v1/learners", headers=office_hdr).json()["items"][0]["phone"]
