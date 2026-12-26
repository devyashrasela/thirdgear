"""Per-course billing, refunds, stored GST and per-course extra-lesson fees."""

from app.models import Entry
from app.modules.finance.gst import tax_summary
from tests.integration.test_gap_fixes import (
    PASSWORD,
    account,
    add,
    at,
    enrolment,
    login_headers,
    school,  # noqa: F401
    slot,
)


def test_a_rate_change_does_not_retax_recorded_charges():
    lines = [
        {"id": "a", "data": {"amount_paise": 45_000, "government_paise": 0, "gst_paise": 6_864, "gst_rate_percent": 18}},
        {"id": "b", "data": {"amount_paise": 45_000, "government_paise": 0, "gst_paise": 2_142, "gst_rate_percent": 5}},
    ]
    tax = tax_summary(lines, rate_percent=28, gstin="")
    assert tax["cgst_paise"] + tax["sgst_paise"] == 9_006
    assert tax["taxable_paise"] == 90_000 - 9_006
    assert tax["rate_percent"] is None
    assert [line["gst_paise"] for line in tax["lines"]] == [6_864, 2_142]


def test_course_bill_refund_and_own_extra_lesson_fee(school):  # noqa: F811
    db, client, rows = school
    desk = rows["desk"]
    owner = account(db, "owner")
    owner_header = login_headers(client, owner.email, PASSWORD)
    course = rows["course"]
    changed = client.patch(
        f"/api/v1/courses/{course.id}", json={"extra_lesson_paise": 60_000}, headers=owner_header
    )
    assert changed.status_code == 200 and changed.json()["extra_lesson_paise"] == 60_000

    en, other = enrolment(db, rows), enrolment(db, rows, "refresher")
    en.credits = 0
    learner_id = rows["learner"].id
    add(db, Entry(kind="charge", learner_id=learner_id, author="desk",
                  data={"amount_paise": 70_000, "enrollment_id": other.id, "course_id": other.course_id}))
    booked = client.post(
        "/api/v1/bookings",
        json={"enrollment_id": en.id, "slot_id": slot(at(3), rows["man"], rows["car"]), "accept_extra_paise": 60_000},
        headers={**desk, "Idempotency-Key": "extra"},
    )
    assert booked.status_code == 201, booked.text

    def post(path, body, key):
        return client.post(path, json=body, headers={**desk, "Idempotency-Key": key})

    money = {"learner_id": learner_id, "description": "x", "method": "cash"}
    assert post("/api/v1/payments", {**money, "amount_paise": 130_000}, "pay").status_code == 201
    balance = client.get(f"/api/v1/enrollments/{en.id}/balance", headers=desk).json()
    assert (balance["charged_paise"], balance["paid_paise"], balance["due_paise"]) == (60_000, 60_000, 0)
    bill = post(f"/api/v1/learners/{learner_id}/invoices?enrollment_id={en.id}", None, "inv").json()
    assert bill["data"]["charged_paise"] == 60_000
    assert [p["data"]["amount_paise"] for p in bill["data"]["payments"]] == [60_000]

    # No credit yet, so nothing can be handed back.
    assert post("/api/v1/refunds", {**money, "amount_paise": 100}, "early").status_code == 409
    cancel = client.post(
        f"/api/v1/bookings/{booked.json()['id']}/cancel",
        json={"expected_version": 1, "accepted_credit_cost": 0},
        headers={**desk, "Idempotency-Key": "cancel"},
    )
    assert cancel.status_code == 200, cancel.text
    url = f"/api/v1/learners/{learner_id}/billing"
    assert client.get(url, headers=desk).json()["due_paise"] == -60_000
    assert post("/api/v1/refunds", {**money, "amount_paise": 60_001}, "much").status_code == 409
    refund = post("/api/v1/refunds", {**money, "amount_paise": 60_000}, "back")
    assert refund.status_code == 201, refund.text
    assert refund.json()["data"]["amount_paise"] == -60_000
    assert post("/api/v1/refunds", {**money, "amount_paise": 60_000}, "back").json()["id"] == refund.json()["id"]
    assert client.get(url, headers=desk).json()["due_paise"] == 0
    # The other course keeps the money that settled it.
    assert client.get(f"/api/v1/enrollments/{other.id}/balance", headers=desk).json()["due_paise"] == 0
    # A new charge is not treated as paid by refunded money.
    post("/api/v1/charges", {"learner_id": learner_id, "amount_paise": 1_000, "description": "late"}, "late")
    assert client.get("/api/v1/reports/debtors", headers=desk).json()["debtors"][0]["due_paise"] == 1_000
