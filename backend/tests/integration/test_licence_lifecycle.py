"""From a booked driving test to its result, retests, renewals and reviews."""

from datetime import timedelta

from app.models import Booking, Entry, Notice, Vehicle
from app.modules.operational_reports.service import first_try_results
from tests.integration.test_gap_fixes import (  # noqa: F401
    PASSWORD,
    account,
    add,
    at,
    booked_test,
    day,
    enrolment,
    entries,
    login_headers,
    school,
    slot,
)


def test_a_test_is_closed_by_its_result_not_by_lesson_notes(school):  # noqa: F811
    db, client, rows = school
    booking = booked_test(db, rows)
    booking.starts_at, booking.ends_at = at(-1), at(-1) + timedelta(minutes=45)
    done = client.post(
        f"/api/v1/bookings/{booking.id}/complete",
        json={"skill": "Clutch", "level": 3, "notes": "ok"},
        headers={**rows["desk"], "Idempotency-Key": "notes"},
    )
    assert done.status_code == 409 and done.json()["error"]["code"] == "TEST_STATUS"

    (attempt,) = entries(db, "attempt")
    path = f"/api/v1/attempts/{attempt.id}"
    assert client.patch(f"{path}?result=maybe", headers=rows["desk"]).status_code == 422
    assert client.patch(f"{path}?result=failed", headers=rows["desk"]).status_code == 200
    again = client.patch(f"{path}?result=failed", headers=rows["desk"])
    assert again.status_code == 200 and again.json()["data"]["result"] == "failed"
    other = client.patch(f"{path}?result=passed", headers=rows["desk"])
    assert other.status_code == 409 and other.json()["error"]["code"] == "TEST_STATUS"
    assert len(notices(db)) == 1


def notices(db):
    db.flush()
    return [n for n in db.tables[Notice].values() if n.dedupe.startswith("test-")]


def test_cancelling_a_retest_keeps_the_failed_stage(school):  # noqa: F811
    db, client, rows = school
    booking = booked_test(db, rows)
    (case,) = entries(db, "licence")
    add(
        db,
        Entry(
            kind="attempt",
            learner_id=case.learner_id,
            author="desk",
            data={"licence_id": case.id, "booking_id": "earlier", "result": "failed"},
        ),
    )
    res = client.post(
        f"/api/v1/bookings/{booking.id}/cancel",
        json={"expected_version": booking.version, "accepted_credit_cost": 0},
        headers={**rows["desk"], "Idempotency-Key": "cancel"},
    )
    assert res.status_code == 200, res.text
    assert case.data["stage"] == "failed"


def test_a_pass_allows_the_other_vehicle_class_only(school):  # noqa: F811
    db, client, rows = school
    booking = booked_test(db, rows)
    booking.starts_at, booking.ends_at = at(-1), at(-1) + timedelta(minutes=45)
    (case,) = entries(db, "licence")
    (attempt,) = entries(db, "attempt")
    client.patch(f"/api/v1/attempts/{attempt.id}?result=passed", headers=rows["desk"])
    (item,) = client.get("/api/v1/licences", headers=rows["desk"]).json()["items"]
    assert item["test_enrollment_id"] is None

    car_again = client.post(
        f"/api/v1/licences/{case.id}/attempts",
        json={
            "enrollment_id": booking.enrollment_id,
            "slot_id": slot(at(5), rows["man"], rows["car"]),
        },
        headers={**rows["desk"], "Idempotency-Key": "car"},
    )
    assert car_again.json()["error"]["code"] == "TEST_STATUS"

    rows["course"].vehicle_class = "two_wheeler"
    scooter = add(db, Vehicle(label="Scooter", vehicle_class="two_wheeler"))
    two = enrolment(db, rows)
    rows["course"].vehicle_class = "car"
    two.course_id = add(
        db,
        type(rows["course"])(
            name="Scooter",
            fee_paise=1,
            lesson_minutes=45,
            lessons=5,
            vehicle_class="two_wheeler",
            description="",
        ),
    ).id
    rows["man"].vehicle_classes = ["car", "two_wheeler"]
    booked = client.post(
        f"/api/v1/licences/{case.id}/attempts",
        json={"enrollment_id": two.id, "slot_id": slot(at(5), rows["man"], scooter)},
        headers={**rows["desk"], "Idempotency-Key": "scooter"},
    )
    assert booked.status_code == 200, booked.text


def test_a_renewed_licence_keeps_the_old_one_and_counts_tries_afresh(school):  # noqa: F811
    db, client, rows = school
    learner_id = rows["learner"].id
    old = {"issued_on": str(day(-300)), "eligible_on": str(day(-270)), "expires_on": str(day(-100))}
    case = add(
        db,
        Entry(kind="licence", learner_id=learner_id, author="desk", data={**old, "stage": "passed"}),
    )
    res = client.post(
        "/api/v1/licences",
        json={"learner_id": learner_id, "issued_on": str(day(-40))},
        headers=rows["desk"],
    )
    assert res.status_code == 200, res.text
    assert case.data["stage"] == "learner_licence"
    assert case.data["history"] == [{**old, "stage": "passed"}]

    for renewal, result, when in ((0, "failed", -200), (1, "passed", -1)):
        test = add(
            db,
            Booking(
                learner_id=learner_id,
                instructor_id=rows["man"].id,
                vehicle_id=rows["car"].id,
                starts_at=at(when),
                ends_at=at(when) + timedelta(minutes=45),
                kind="test",
                status="complete",
            ),
        )
        data = {"licence_id": case.id, "booking_id": test.id, "result": result, "renewal": renewal}
        add(db, Entry(kind="attempt", learner_id=learner_id, author="desk", data=data))
    assert sorted(first_try_results(db, start=day(-365), end=day(0))) == ["failed", "passed"]


def test_reviews_need_a_passed_test(school):  # noqa: F811
    db, client, rows = school
    user = account(db, "learner", learner_id=rows["learner"].id)
    headers = login_headers(client, user.email, PASSWORD)
    body = {"rating": 5, "comment": "Good"}
    assert client.post("/api/v1/me/reviews", json=body, headers=headers).status_code == 409
