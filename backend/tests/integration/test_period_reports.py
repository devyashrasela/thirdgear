"""First-try passes by test date, vehicle running cost and a readable CSV."""

from datetime import timedelta

from app.models import Booking, Entry
from app.modules.operational_reports.service import operational_metrics
from tests.integration.test_gap_fixes import (
    PASSWORD,
    account,
    add,
    at,
    day,
    login_headers,
    school,  # noqa: F401
)


def test_first_try_uses_the_test_date_and_skips_cancelled_tests(school):  # noqa: F811
    db, client, rows = school
    learner_id = rows["learner"].id

    def test(offset, result, *, booked, status="complete"):
        start = at(offset)
        booking = add(db, Booking(learner_id=learner_id, instructor_id=rows["man"].id, vehicle_id=rows["car"].id,
                                  starts_at=start, ends_at=start + timedelta(hours=1), status=status, kind="test"))
        add(db, Entry(kind="attempt", learner_id=learner_id, author="desk", created_at=at(booked),
                      data={"licence_id": "case", "booking_id": booking.id, "result": result}))

    test(-12, "cancelled", booked=-20, status="cancelled")
    # Booked long before the period, taken inside it.
    test(-5, "passed", booked=-19)
    test(-2, "failed", booked=-3)

    owner = account(db, "owner")
    header = login_headers(client, owner.email, PASSWORD)
    body = client.get(f"/api/v1/reports/summary?start={day(-6)}&end={day(0)}", headers=header).json()
    assert (body["first_attempts"], body["first_passes"]) == (1, 1)
    one_day = operational_metrics(db, start=day(-5), end=day(-5))
    assert (one_day["first_attempts"], one_day["first_passes"]) == (1, 1)


def test_running_cost_per_vehicle_and_csv_has_no_python_objects(school):  # noqa: F811
    db, client, rows = school
    car, other = rows["car"], rows["other_car"]
    start = at(-1)
    for minutes in (60, 30):
        add(db, Booking(learner_id=rows["learner"].id, instructor_id=rows["man"].id, vehicle_id=car.id,
                        starts_at=start, ends_at=start + timedelta(minutes=minutes), status="complete", kind="lesson"))
    for kind, vehicle, data in (
        ("costs", car, {"amount_paise": 10_000, "category": "fuel"}),
        ("costs", car, {"amount_paise": 5_001}),
        ("fines", car, {"amount_paise": 50_000}),
        ("costs", other, {"amount_paise": 700, "category": "repair"}),
        ("incident", car, {"status": "open"}),
    ):
        add(db, Entry(kind=kind, vehicle_id=vehicle.id, author="desk", data=data, created_at=start))

    owner = account(db, "owner")
    header = login_headers(client, owner.email, PASSWORD)
    window = f"start={day(-1)}&end={day(0)}"
    costs = client.get(f"/api/v1/reports/summary?{window}", headers=header).json()["running_costs"]
    first, second = costs["vehicles"]
    assert (first["vehicle"], first["fuel_paise"], first["other_paise"], first["fines_paise"]) == ("Car 1", 10_000, 5_001, 50_000)
    assert (first["total_paise"], first["per_lesson_paise"], first["per_hour_paise"]) == (65_001, 32_501, 43_334)
    assert (second["total_paise"], second["per_lesson_paise"]) == (700, None)
    assert costs["fleet"]["total_paise"] == 65_701
    text = client.get(f"/api/v1/reports/export?{window}", headers=header).text
    assert "running_costs,Car 1 per_lesson,325.01,INR" in text
    assert "running_costs,Fleet total,657.01,INR" in text
    assert "fines,Car 1,500.00,INR" in text
    assert "breakdown_stats,Car 1 breakdowns,1" in text
    assert "{" not in text and "[" not in text
