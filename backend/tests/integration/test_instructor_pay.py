"""Per-instructor rates, booking-kind breakdown and exact rounding."""

from datetime import timedelta

from app.models import Booking, Entry
from tests.integration.test_gap_fixes import (
    PASSWORD,
    account,
    add,
    at,
    day,
    login_headers,
    school,  # noqa: F401
)


def test_own_rate_is_kept_and_reaches_the_reports(school, monkeypatch):  # noqa: F811
    db, client, rows = school
    owner = account(db, "owner")
    header = login_headers(client, owner.email, PASSWORD)
    man, woman = rows["man"], rows["woman"]

    def book(teacher, hour, minutes, kind, status="complete"):
        start = at(-1, hour)
        return add(
            db,
            Booking(
                learner_id=rows["learner"].id,
                instructor_id=teacher.id,
                vehicle_id=rows["car"].id,
                starts_at=start,
                ends_at=start + timedelta(minutes=minutes),
                status=status,
                kind=kind,
            ),
        )

    book(man, 7, 45, "lesson")
    test = book(man, 9, 30, "test")
    add(
        db,
        Entry(
            kind="attempt",
            learner_id=rows["learner"].id,
            author=owner.id,
            data={"booking_id": test.id, "result": "passed"},
        ),
    )
    book(man, 10, 30, "test")  # A legacy completed test without a grade earns nothing.
    scheduled = book(man, 11, 30, "test", status="scheduled")
    book(woman, 7, 1, "trial")
    rejected = client.post(
        f"/api/v1/bookings/{scheduled.id}/complete",
        json={"skill": "Clutch", "level": 3, "notes": "Test"},
        headers={**rows["desk"], "Idempotency-Key": "reject-test-completion"},
    )
    assert (
        rejected.status_code == 409
        and rejected.json()["error"]["code"] == "TEST_STATUS"
    )

    url = f"/api/v1/instructors/{man.id}/pay-rate"
    assert (
        client.put(
            url, json={"hourly_rate_paise": 40_000}, headers=rows["desk"]
        ).status_code
        == 403
    )
    assert (
        client.put(url, json={"hourly_rate_paise": 500_001}, headers=header).status_code
        == 422
    )
    monkeypatch.setattr(
        "app.modules.operational_reports.service.now", lambda: at(-1, 8)
    )
    for _ in range(2):
        assert (
            client.put(
                url, json={"hourly_rate_paise": 40_000}, headers=header
            ).status_code
            == 200
        )
    assert (
        len([row for row in db.tables[Entry].values() if row.kind == "pay_rate"]) == 1
    )
    # A second different rate saved at the same clock instant wins in write order.
    assert (
        client.put(url, json={"hourly_rate_paise": 45_000}, headers=header).status_code
        == 200
    )
    monkeypatch.setattr("app.modules.operational_reports.service.now", lambda: at(0))
    window = f"start={day(-1)}&end={day(-1)}&hourly_rate_paise=30030"
    pay = client.get(f"/api/v1/reports/instructor-pay?{window}", headers=header).json()
    arun, priya = pay["items"]
    assert arun["earnings_paise"] == 45_023 and arun["hourly_rates_paise"] == [
        30_030,
        45_000,
    ]
    assert arun["minutes_by_kind"] == {"lesson": 45, "extra": 0, "test": 30, "trial": 0}
    # 500.5 paise rounds up, where float rounding would have gone down to 500.
    assert priya["earnings_paise"] == 501
    summary = client.get(f"/api/v1/reports/summary?{window}", headers=header).json()
    assert summary["instructor_pay_paise"] == pay["total_earnings_paise"] == 45_524
    csv_text = client.get(f"/api/v1/reports/export?{window}", headers=header).text
    assert "pay_by_instructor,Arun earnings,450.23,INR" in csv_text

    assert (
        client.put(url, json={"hourly_rate_paise": None}, headers=header).status_code
        == 200
    )
    cleared = client.get(
        f"/api/v1/reports/instructor-pay?{window}", headers=header
    ).json()
    assert cleared["items"] == pay["items"]
    assert cleared["rates"][0]["hourly_rate_paise"] is None
