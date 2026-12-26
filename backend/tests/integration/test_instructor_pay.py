"""Per-instructor rates, booking-kind breakdown and exact rounding."""

from datetime import timedelta

from app.models import Booking
from tests.integration.test_gap_fixes import (
    PASSWORD,
    account,
    add,
    at,
    day,
    login_headers,
    school,  # noqa: F401
)


def test_own_rate_is_kept_and_reaches_the_reports(school):  # noqa: F811
    db, client, rows = school
    owner = account(db, "owner")
    header = login_headers(client, owner.email, PASSWORD)
    man, woman = rows["man"], rows["woman"]
    for teacher, hour, minutes, kind in ((man, 7, 45, "lesson"), (man, 9, 30, "test"), (woman, 7, 1, "trial")):
        start = at(-1, hour)
        add(db, Booking(learner_id=rows["learner"].id, instructor_id=teacher.id, vehicle_id=rows["car"].id,
                        starts_at=start, ends_at=start + timedelta(minutes=minutes), status="complete", kind=kind))
    url = f"/api/v1/instructors/{man.id}/pay-rate"
    assert client.put(url, json={"hourly_rate_paise": 40_000}, headers=rows["desk"]).status_code == 403
    assert client.put(url, json={"hourly_rate_paise": 500_001}, headers=header).status_code == 422
    assert client.put(url, json={"hourly_rate_paise": 40_000}, headers=header).status_code == 200

    window = f"start={day(-1)}&end={day(-1)}&hourly_rate_paise=30030"
    pay = client.get(f"/api/v1/reports/instructor-pay?{window}", headers=header).json()
    arun, priya = pay["items"]
    assert arun["earnings_paise"] == 50_000 and arun["hourly_rate_paise"] == 40_000
    assert arun["minutes_by_kind"] == {"lesson": 45, "extra": 0, "test": 30, "trial": 0}
    # 500.5 paise rounds up, where float rounding would have gone down to 500.
    assert priya["earnings_paise"] == 501
    summary = client.get(f"/api/v1/reports/summary?{window}", headers=header).json()
    assert summary["instructor_pay_paise"] == pay["total_earnings_paise"] == 50_501
    csv_text = client.get(f"/api/v1/reports/export?{window}", headers=header).text
    assert "pay_by_instructor,Arun earnings,500.00,INR" in csv_text

    assert client.put(url, json={"hourly_rate_paise": None}, headers=header).status_code == 200
    cleared = client.get(f"/api/v1/reports/instructor-pay?{window}", headers=header).json()
    assert cleared["items"][0]["hourly_rate_paise"] == 30_030
