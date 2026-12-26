"""Signing the enrolment form, from the learner's account or through a signing link."""

from base64 import b64encode
from datetime import timedelta

import jwt

from app.models import Course, Enrollment, Entry, Learner, now
from app.scripts.seed import DEFAULT_COURSES, seed_catalogue
from tests.integration.test_core_journey import (
    InMemorySession,
    login_headers,
    make_client,
)
from tests.integration.test_gap_fixes import PASSWORD, account, add

PNG = "data:image/png;base64," + b64encode(b"\x89PNG\r\n\x1a\nstroke").decode()


def school():
    db = InMemorySession()
    seed_catalogue(db)
    course = next(c for c in db.tables[Course].values() if c.name == DEFAULT_COURSES[1]["name"])
    learner = add(db, Learner(name="Aarav", phone="+919820011223"))
    enrollment = add(
        db, Enrollment(enquiry_id="e1", learner_id=learner.id, course_id=course.id, credits=20)
    )
    desk = account(db, "receptionist")
    pupil = account(db, "learner", learner_id=learner.id)
    return db, course, enrollment, desk, pupil


def signatures(db):
    return [e for e in db.tables.get(Entry, {}).values() if e.kind == "signature"]


def link_token(client, desk, enrollment):
    headers = login_headers(client, desk.email, PASSWORD)
    response = client.post(f"/api/v1/enrollments/{enrollment.id}/signing-link", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["token"], headers


def test_learner_signs_through_a_link_without_an_account():
    db, _, enrollment, desk, _ = school()
    with make_client(db) as client:
        token, headers = link_token(client, desk, enrollment)
        form = client.post("/api/v1/signing/view", json={"token": token}).json()
        assert form["name"] == "Aarav" and "Lessons cancelled" in form["terms"]
        body = {"token": token, "name": " Aarav K ", "signature": PNG, "version": form["version"]}
        assert client.post("/api/v1/signing/sign", json=body).status_code == 200
        # A second submission neither fails nor overwrites the first.
        again = client.post("/api/v1/signing/sign", json={**body, "name": "Someone else"})
        assert again.status_code == 200
        assert len(signatures(db)) == 1
        assert signatures(db)[0].data["signed_name"] == "Aarav K"

        # Once signed, the link gives away nothing about the learner.
        after = client.post("/api/v1/signing/view", json={"token": token}).json()
        assert set(after) == {"signed_at", "course"}

        copy = client.get(f"/api/v1/enrollments/{enrollment.id}/form", headers=headers).json()
        assert copy["signature"] == PNG and copy["terms"] == form["terms"]
        assert copy["via"] == "link"
        assert (
            client.post(f"/api/v1/enrollments/{enrollment.id}/signing-link", headers=headers)
            .status_code
            == 409
        )


def test_signed_copy_keeps_the_wording_after_prices_change():
    db, course, enrollment, desk, pupil = school()
    with make_client(db) as client:
        headers = login_headers(client, pupil.email, PASSWORD)
        path = f"/api/v1/enrollments/{enrollment.id}"
        form = client.get(f"{path}/form", headers=headers).json()
        body = {"name": "Aarav", "signature": PNG, "version": form["version"]}
        assert client.post(f"{path}/acknowledge", headers=headers, json=body).status_code == 200
        course.fee_paise += 100_000
        assert client.get(f"{path}/form", headers=headers).json()["terms"] == form["terms"]


def test_signing_refuses_bad_links_drawings_and_stale_wording():
    db, course, enrollment, desk, pupil = school()
    with make_client(db) as client:
        token, headers = link_token(client, desk, enrollment)
        form = client.post("/api/v1/signing/view", json={"token": token}).json()
        good = {"token": token, "name": "Aarav", "signature": PNG, "version": form["version"]}

        def refused(body, status, code):
            response = client.post("/api/v1/signing/sign", json=body)
            assert response.status_code == status, response.text
            assert response.json()["error"]["code"] == code

        for drawing in (
            "data:image/svg+xml;base64,PHN2Zz4=",
            "data:image/png;base64,not-base64!",
            "data:image/png;base64," + b64encode(b"<script>").decode(),
        ):
            refused({**good, "signature": drawing}, 422, "INVALID_SIGNATURE")
        assert client.post("/api/v1/signing/sign", json={**good, "name": "  "}).status_code == 422

        # A sign-in token is not a signing link, and a signing link does not sign anyone in.
        refused({**good, "token": headers["Authorization"][7:]}, 410, "SIGN_LINK_INVALID")
        bearer = {"Authorization": f"Bearer {token}"}
        assert client.get("/api/v1/enrollments", headers=bearer).status_code == 401

        claims = jwt.decode(token, options={"verify_signature": False})
        expired = jwt.encode(
            {**claims, "exp": now() - timedelta(minutes=1)},
            client.app.state.settings.jwt_secret.get_secret_value(),
            algorithm="HS256",
        )
        refused({**good, "token": expired}, 410, "SIGN_LINK_INVALID")

        course.fee_paise += 100_000
        refused(good, 409, "FORM_CHANGED")
        assert enrollment.signed_at is None and not signatures(db)

        # Learners cannot make links, and cannot read another learner's form.
        other = add(db, Learner(name="Meera", phone="+919820099999"))
        stranger = account(db, "learner", learner_id=other.id)
        theirs = login_headers(client, stranger.email, PASSWORD)
        path = f"/api/v1/enrollments/{enrollment.id}"
        assert client.get(f"{path}/form", headers=theirs).status_code == 403
        assert client.post(f"{path}/signing-link", headers=theirs).status_code == 403
