"""Sign-in renewal, billing, licence, enrolment and visibility rules."""

from datetime import datetime, time, timedelta
from uuid import uuid4

import pytest

from app.models import (
    Booking,
    Course,
    Enquiry,
    Enrollment,
    Entry,
    Instructor,
    Learner,
    User,
    Vehicle,
)
from app.modules.finance.gst import included_gst
from app.modules.scheduling.rules import IST
from app.security import issue, passwords
from tests.integration.test_core_journey import (
    InMemorySession,
    login_headers,
    make_client,
)

PASSWORD = "test-pass-1234"


def day(offset: int):
    return datetime.now(IST).date() + timedelta(days=offset)


def at(offset: int, hour: int = 7) -> datetime:
    return datetime.combine(day(offset), time(hour), tzinfo=IST)


def slot(start: datetime, teacher: Instructor, car: Vehicle) -> str:
    return f"{int(start.timestamp())}.{teacher.id}.{car.id}"


def add(db, row):
    db.add(row)
    db.commit()
    return row


def account(db, role: str, **fields) -> User:
    return add(
        db,
        User(
            id=str(uuid4()),
            email=f"{uuid4().hex}@firstgear.test",
            name=role,
            role=role,
            password_hash=passwords.hash(PASSWORD),
            **fields,
        ),
    )


@pytest.fixture
def school():
    db = InMemorySession()
    rows = {
        "learner": add(db, Learner(name="Asha", phone="+919800000001", pickup="12 Baner Road")),
        "course": add(
            db,
            Course(
                name="Car + Licence",
                fee_paise=1_050_000,
                lesson_minutes=45,
                lessons=20,
                vehicle_class="car",
                description="",
            ),
        ),
        "refresher": add(
            db,
            Course(
                name="Refresher",
                fee_paise=70_000,
                lesson_minutes=60,
                lessons=1,
                vehicle_class="car",
                description="",
            ),
        ),
        "car": add(db, Vehicle(label="Car 1", vehicle_class="car")),
        "other_car": add(db, Vehicle(label="Car 2", vehicle_class="car")),
        "man": add(db, Instructor(name="Arun", gender="male")),
        "woman": add(db, Instructor(name="Priya", gender="female")),
    }
    with make_client(db) as client:
        desk = account(db, "receptionist")
        rows["desk"] = login_headers(client, desk.email, PASSWORD)
        yield db, client, rows


def enrolment(db, rows, course: str = "course") -> Enrollment:
    course_row = rows[course]
    enquiry = add(
        db,
        Enquiry(learner_id=rows["learner"].id, course_id=course_row.id, source="phone"),
    )
    return add(
        db,
        Enrollment(
            enquiry_id=enquiry.id,
            learner_id=rows["learner"].id,
            course_id=course_row.id,
            credits=course_row.lessons,
        ),
    )


def entries(db, kind: str) -> list[Entry]:
    db.flush()
    return [e for e in db.tables[Entry].values() if e.kind == kind]


def test_session_cookie_renews_access_and_logout_ends_both(school):
    db, client, _ = school
    owner = account(db, "owner")
    signed_in = client.post(
        "/api/v1/auth/login", json={"email": owner.email, "password": PASSWORD}
    )
    assert "Max-Age=43200" in signed_in.headers["set-cookie"]
    assert "HttpOnly" in signed_in.headers["set-cookie"]
    cookie = client.cookies["thirdgear_session"]
    # The cookie token only buys access tokens.
    bearer = {"Authorization": f"Bearer {cookie}"}
    assert client.get("/api/v1/auth/me", headers=bearer).status_code == 401

    request = type("Request", (), {"app": client.app})()
    stale = issue(request, owner, timedelta(seconds=-1))
    stale_header = {"Authorization": f"Bearer {stale}"}
    assert client.get("/api/v1/auth/me", headers=stale_header).status_code == 401

    renewed = client.get("/api/v1/auth/session")
    assert renewed.status_code == 200
    access = renewed.json()["access_token"]
    assert access != cookie
    header = {"Authorization": f"Bearer {access}"}
    assert client.get("/api/v1/auth/me", headers=header).status_code == 200

    assert client.post("/api/v1/auth/logout", headers=header).status_code == 200
    assert client.get("/api/v1/auth/me", headers=header).status_code == 401
    client.cookies.set("thirdgear_session", cookie, path="/api/v1/auth")
    assert client.get("/api/v1/auth/session").status_code == 401


def test_access_token_cannot_be_used_as_a_session_cookie(school):
    db, client, rows = school
    token = rows["desk"]["Authorization"].removeprefix("Bearer ")
    client.cookies.clear()
    client.cookies.set("thirdgear_session", token, path="/api/v1/auth")
    assert client.get("/api/v1/auth/session").status_code == 401


@pytest.mark.parametrize("course,price", [("refresher", 70_000), ("course", 45_000)])
def test_extra_lesson_price_depends_on_the_course(school, course, price):
    db, client, rows = school
    en = enrolment(db, rows, course)
    en.credits = 0
    listed = client.get("/api/v1/enrollments", headers=rows["desk"]).json()["items"]
    assert listed[0]["extra_lesson_paise"] == price

    body = {"enrollment_id": en.id, "slot_id": slot(at(3), rows["man"], rows["car"])}
    wrong = client.post(
        "/api/v1/bookings",
        json={**body, "accept_extra_paise": 115_000 - price},
        headers={**rows["desk"], "Idempotency-Key": "wrong"},
    )
    assert wrong.status_code == 409
    booked = client.post(
        "/api/v1/bookings",
        json={**body, "accept_extra_paise": price},
        headers={**rows["desk"], "Idempotency-Key": "right"},
    )
    assert booked.status_code == 201, booked.text
    (charge,) = entries(db, "charge")
    assert charge.data["amount_paise"] == price
    _, cgst, sgst = included_gst(price, 18)
    assert charge.data["gst_paise"] == cgst + sgst


def booked_test(db, rows, *, eligible: int = 2, expires: int = 20) -> Booking:
    en = enrolment(db, rows)
    learner_id = rows["learner"].id
    add(
        db,
        Booking(
            learner_id=learner_id,
            enrollment_id=en.id,
            instructor_id=rows["man"].id,
            vehicle_id=rows["car"].id,
            starts_at=at(-3),
            ends_at=at(-3) + timedelta(minutes=45),
            status="complete",
        ),
    )
    booking = add(
        db,
        Booking(
            learner_id=learner_id,
            enrollment_id=en.id,
            instructor_id=rows["man"].id,
            vehicle_id=rows["car"].id,
            starts_at=at(5),
            ends_at=at(5) + timedelta(minutes=45),
            kind="test",
        ),
    )
    case = add(
        db,
        Entry(
            kind="licence",
            learner_id=learner_id,
            author="desk",
            data={
                "issued_on": str(day(eligible - 30)),
                "eligible_on": str(day(eligible)),
                "expires_on": str(day(expires)),
                "stage": "booked",
            },
        ),
    )
    add(
        db,
        Entry(
            kind="attempt",
            learner_id=learner_id,
            author="desk",
            data={"licence_id": case.id, "booking_id": booking.id, "result": "pending"},
        ),
    )
    return booking


def move(client, rows, booking, start, car, key):
    return client.post(
        f"/api/v1/bookings/{booking.id}/reschedule",
        json={"expected_version": booking.version, "slot_id": slot(start, rows["man"], car)},
        headers={**rows["desk"], "Idempotency-Key": key},
    )


def test_moving_a_driving_test_repeats_the_booking_checks(school):
    db, client, rows = school
    booking = booked_test(db, rows)
    for key, start in (("early", at(1)), ("late", at(21))):
        refused = move(client, rows, booking, start, rows["car"], key)
        assert refused.json()["error"]["code"] == "TEST_DATE"
    refused = move(client, rows, booking, at(6), rows["other_car"], "car")
    assert refused.json()["error"]["code"] == "PRACTICE_CAR"
    assert booking.starts_at == at(5)

    offered = client.get(
        f"/api/v1/bookings/{booking.id}/slots?date={day(6)}", headers=rows["desk"]
    ).json()["slots"]
    assert offered and {s["vehicle_label"] for s in offered} == {"Car 1"}
    outside = client.get(
        f"/api/v1/bookings/{booking.id}/slots?date={day(1)}", headers=rows["desk"]
    )
    assert outside.json()["error"]["code"] == "TEST_DATE"

    assert move(client, rows, booking, at(6), rows["car"], "ok").status_code == 200


def test_test_can_move_to_another_car_while_practice_car_is_off_road(school):
    db, client, rows = school
    booking = booked_test(db, rows)
    rows["car"].status = "garage"
    moved = move(client, rows, booking, at(6), rows["other_car"], "garage")
    assert moved.status_code == 200, moved.text


def test_result_requires_an_ended_test_without_pending_reassignment(school, monkeypatch):
    db, client, rows = school
    booking = booked_test(db, rows)
    (attempt,) = entries(db, "attempt")
    listed = client.get("/api/v1/licences", headers=rows["desk"])
    assert listed.status_code == 200
    case = listed.json()["items"][0]
    assert case["attempt_id"] == attempt.id
    assert datetime.fromisoformat(case["test_ends_at"]) == booking.ends_at
    assert case["test_status"] == "scheduled"
    path = f"/api/v1/attempts/{attempt.id}?result=passed"
    monkeypatch.setattr("app.routers.records.now", lambda: booking.starts_at)

    early = client.patch(path, headers=rows["desk"])
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "TEST_NOT_ENDED"
    assert attempt.data["result"] == "pending"

    monkeypatch.setattr("app.routers.records.now", lambda: booking.ends_at)
    booking.status = "needs_reassignment"
    blocked = client.patch(path, headers=rows["desk"])
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "TEST_STATUS"
    assert attempt.data["result"] == "pending"

    booking.status = "scheduled"
    recorded = client.patch(path, headers=rows["desk"])
    assert recorded.status_code == 200
    assert recorded.json()["data"]["result"] == "passed"
    assert booking.status == "complete"


def test_saving_licence_dates_again_keeps_the_stage(school):
    db, client, rows = school
    booked_test(db, rows)
    saved = client.post(
        "/api/v1/licences",
        json={"learner_id": rows["learner"].id, "issued_on": str(day(-29))},
        headers=rows["desk"],
    )
    assert saved.status_code == 200
    assert saved.json()["data"]["stage"] == "booked"
    assert saved.json()["data"]["issued_on"] == str(day(-29))
    assert len(entries(db, "licence")) == 1


def test_repeat_enquiries_keep_one_licence_record(school):
    db, client, rows = school
    lead = {
        "name": "Ravi",
        "phone": "+919800000002",
        "course_id": rows["course"].id,
        "learner_licence_issued_on": str(day(-10)),
        "consent": True,
    }
    for key, issued in (("one", day(-10)), ("two", day(-5))):
        res = client.post(
            "/api/v1/enquiries",
            json={**lead, "learner_licence_issued_on": str(issued)},
            headers={**rows["desk"], "Idempotency-Key": key},
        )
        assert res.status_code == 201, res.text
    (case,) = entries(db, "licence")
    assert case.data["issued_on"] == str(day(-10))


def test_direct_enrolment_is_not_counted_as_an_enquiry(school):
    db, client, rows = school
    owner = account(db, "owner")
    header = login_headers(client, owner.email, PASSWORD)
    url = f"/api/v1/learners/{rows['learner'].id}/enrol"
    enrolled = client.post(url, json={"course_id": rows["course"].id}, headers=header)
    assert enrolled.status_code == 201, enrolled.text
    report = client.get("/api/v1/reports/summary", headers=header).json()
    assert report["enquiries"] == 0 and report["converted"] == 0
    (charge,) = entries(db, "charge")
    # The 1,000 rupee government fee stays untaxed.
    _, cgst, sgst = included_gst(950_000, 18)
    assert charge.data["amount_paise"] == 1_050_000
    assert charge.data["gst_paise"] == cgst + sgst


def test_direct_enrolment_converts_an_open_enquiry(school):
    db, client, rows = school
    lead = add(
        db,
        Enquiry(learner_id=rows["learner"].id, course_id=rows["course"].id, source="phone"),
    )
    res = client.post(
        f"/api/v1/learners/{rows['learner'].id}/enrol",
        json={"course_id": rows["course"].id},
        headers=rows["desk"],
    )
    assert res.status_code == 201, res.text
    assert res.json()["enquiry_id"] == lead.id
    assert lead.stage == "converted"
    assert len(db.tables[Enquiry]) == 1


def test_parent_account_keeps_the_first_child_when_another_is_added(school):
    db, client, rows = school
    other = add(db, Learner(name="Kabir", phone="+919800000003"))
    body = {"email": "parent@firstgear.test", "name": "Meera", "password": PASSWORD}
    first = f"/api/v1/learners/{rows['learner'].id}/parents"
    assert client.post(first, json=body, headers=rows["desk"]).status_code == 201
    assert client.post(first, json=body, headers=rows["desk"]).status_code == 201
    second = client.post(
        f"/api/v1/learners/{other.id}/parents", json=body, headers=rows["desk"]
    )
    assert second.status_code == 201
    (parent,) = [u for u in db.tables[User].values() if u.role == "parent"]
    assert parent.learner_id == rows["learner"].id


@pytest.mark.parametrize("paise", [0, 1, 45_000, 70_000, 750_000, 950_000, 999_999])
def test_included_gst_adds_back_to_the_price(paise):
    taxable, cgst, sgst = included_gst(paise, 18)
    assert taxable + cgst + sgst == paise
    assert cgst == sgst
    assert abs((cgst + sgst) - paise * 18 / 118) <= 1


def test_invoice_shows_tax_and_learner_sees_only_their_own(school):
    db, client, rows = school
    learner = account(db, "learner", learner_id=rows["learner"].id)
    stranger_profile = add(db, Learner(name="Kabir", phone="+919800000003"))
    stranger = account(db, "learner", learner_id=stranger_profile.id)
    add(
        db,
        Entry(
            kind="charge",
            learner_id=rows["learner"].id,
            author="desk",
            # A charge raised before GST was recorded.
            data={"amount_paise": 1_050_000, "government_paise": 100_000, "gst_paise": 0},
        ),
    )
    issued = client.post(
        f"/api/v1/learners/{rows['learner'].id}/invoices",
        headers={**rows["desk"], "Idempotency-Key": "inv"},
    ).json()
    tax = issued["data"]["tax"]
    assert tax["rate_percent"] == 18 and tax["gstin"] == ""
    assert tax["government_paise"] == 100_000
    assert tax["taxable_paise"] + tax["cgst_paise"] + tax["sgst_paise"] == 950_000
    assert issued["data"]["charged_paise"] == 1_050_000

    mine = login_headers(client, learner.email, PASSWORD)
    theirs = login_headers(client, stranger.email, PASSWORD)
    listed = client.get("/api/v1/me/invoices", headers=mine).json()["items"]
    assert [i["id"] for i in listed] == [issued["id"]]
    assert client.get("/api/v1/me/invoices", headers=theirs).json()["items"] == []
    assert client.get(f"/api/v1/invoices/{issued['id']}", headers=theirs).status_code == 403
    assert client.get("/api/v1/me/invoices", headers=rows["desk"]).status_code == 403


def test_instructor_sees_contact_details_only_for_pickup_lessons(school):
    db, client, rows = school
    teacher = account(db, "instructor")
    rows["man"].user_id = teacher.id
    for offset, pickup in ((3, True), (4, False)):
        add(
            db,
            Booking(
                learner_id=rows["learner"].id,
                instructor_id=rows["man"].id,
                vehicle_id=rows["car"].id,
                starts_at=at(offset),
                ends_at=at(offset) + timedelta(minutes=45),
                pickup_requested=pickup,
            ),
        )
    header = login_headers(client, teacher.email, PASSWORD)
    # The session double cannot join, so read each booking through the roster filter.
    from app.scheduling import describe

    seen = [describe(db, b, viewer=teacher) for b in db.tables[Booking].values()]
    for item in seen:
        if item["pickup_requested"]:
            assert item["pickup_address"] == "12 Baner Road"
            assert item["learner_phone"] == "+919800000001"
        else:
            assert "pickup_address" not in item and "learner_phone" not in item
    office_view = client.get("/api/v1/bookings", headers=rows["desk"]).json()["items"]
    assert all("learner_phone" not in item for item in office_view)
    add(
        db,
        Entry(
            kind="incident",
            vehicle_id=rows["car"].id,
            author="desk",
            data={"status": "open", "changes": [{"learner_phone": "+919800000001"}]},
        ),
    )
    shown = client.get("/api/v1/incidents", headers=header).json()["items"]
    # A change on someone else's lesson is not theirs to see at all.
    assert shown[0]["data"]["changes"] == []


def test_slot_searches_honour_the_woman_instructor_preference(school):
    db, client, rows = school
    en = enrolment(db, rows)
    url = f"/api/v1/availability?enrollment_id={en.id}&date={day(3)}&preference=female"
    found = client.get(url, headers=rows["desk"]).json()["slots"]
    assert found and {s["instructor_name"] for s in found} == {"Priya"}
    trial = client.get(
        f"/api/v1/enquiries/{en.enquiry_id}/slots?date={day(3)}&preference=female",
        headers=rows["desk"],
    ).json()["slots"]
    assert trial and {s["instructor_name"] for s in trial} == {"Priya"}
