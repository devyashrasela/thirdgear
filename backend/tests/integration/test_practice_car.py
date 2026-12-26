"""Which car a driving test uses, and when another one is allowed."""

from datetime import timedelta

from app.models import Booking, Entry, Notice, Vehicle
from app.modules.scheduling.service import practice_vehicle_id
from tests.integration.test_gap_fixes import (  # noqa: F401
    add,
    at,
    booked_test,
    day,
    enrolment,
    move,
    school,
    slot,
)


def completed(db, rows, car, days_ago: int, kind: str = "lesson") -> None:
    add(
        db,
        Booking(
            learner_id=rows["learner"].id,
            instructor_id=rows["man"].id,
            vehicle_id=car.id,
            starts_at=at(-days_ago),
            ends_at=at(-days_ago) + timedelta(minutes=45),
            kind=kind,
            status="complete",
        ),
    )


def block(db, rows, start) -> None:
    window = {"starts_at": str(start), "ends_at": str(start + timedelta(hours=1))}
    add(db, Entry(kind="vehicle_block", vehicle_id=rows["car"].id, author="desk", data=window))


def ready_learner(db, rows):
    """A learner who practised in Car 1 and may take the test."""
    en = enrolment(db, rows)
    completed(db, rows, rows["car"], 3)
    case = add(
        db,
        Entry(
            kind="licence",
            learner_id=rows["learner"].id,
            author="desk",
            data={
                "issued_on": str(day(-28)),
                "eligible_on": str(day(2)),
                "expires_on": str(day(60)),
                "stage": "learner_licence",
            },
        ),
    )
    return en, case


def test_most_used_car_of_the_class_wins_and_the_latest_breaks_a_tie(school):  # noqa: F811
    db, _, rows = school
    scooter = add(db, Vehicle(label="Scooter 2", vehicle_class="two_wheeler"))
    completed(db, rows, rows["car"], 9)
    completed(db, rows, rows["car"], 8)
    completed(db, rows, rows["other_car"], 4)
    completed(db, rows, scooter, 2)
    completed(db, rows, rows["other_car"], 1, "trial")
    learner = rows["learner"].id
    assert practice_vehicle_id(db, learner, "car") == rows["car"].id
    assert practice_vehicle_id(db, learner, "two_wheeler") == scooter.id
    completed(db, rows, rows["other_car"], 3)
    assert practice_vehicle_id(db, learner, "car") == rows["other_car"].id


def new_test_cars(client, rows, case, en) -> set[str]:
    res = client.get(
        f"/api/v1/licences/{case.id}/slots?enrollment_id={en.id}&date={day(5)}",
        headers=rows["desk"],
    )
    assert res.status_code == 200, res.text
    assert res.json()["practice_vehicle"] == "Car 1"
    return {item["vehicle_label"] for item in res.json()["slots"]}


def book(client, rows, case, en, start, car, key):
    return client.post(
        f"/api/v1/licences/{case.id}/attempts",
        json={"enrollment_id": en.id, "slot_id": slot(start, rows["man"], car)},
        headers={**rows["desk"], "Idempotency-Key": key},
    )


def test_a_new_test_can_use_another_car_while_the_practice_car_is_off_road(school):  # noqa: F811
    db, client, rows = school
    en, case = ready_learner(db, rows)
    assert new_test_cars(client, rows, case, en) == {"Car 1"}
    refused = book(client, rows, case, en, at(5), rows["other_car"], "early")
    assert refused.json()["error"]["code"] == "PRACTICE_CAR"

    rows["car"].status = "garage"
    assert new_test_cars(client, rows, case, en) == {"Car 2"}
    booked = book(client, rows, case, en, at(5), rows["other_car"], "garage")
    assert booked.status_code == 200, booked.text
    assert any("not Car 1" in n.message for n in db.tables[Notice].values())


def test_a_maintenance_block_frees_only_the_blocked_time(school):  # noqa: F811
    db, client, rows = school
    en, case = ready_learner(db, rows)
    block(db, rows, at(5))
    assert new_test_cars(client, rows, case, en) == {"Car 1", "Car 2"}
    refused = book(client, rows, case, en, at(5, 9), rows["other_car"], "later")
    assert refused.json()["error"]["code"] == "PRACTICE_CAR"
    assert book(client, rows, case, en, at(5), rows["other_car"], "blocked").status_code == 200


def test_moving_a_test_off_a_blocked_car_says_so(school):  # noqa: F811
    db, client, rows = school
    booking = booked_test(db, rows)
    block(db, rows, at(6))
    res = client.get(f"/api/v1/bookings/{booking.id}/slots?date={day(6)}", headers=rows["desk"])
    assert res.json()["practice_vehicle"] == "Car 1"
    assert move(client, rows, booking, at(6), rows["other_car"], "moved").status_code == 200
    (notice,) = db.tables[Notice].values()
    assert notice.message.startswith("Your driving test is now on")
    assert "not Car 1" in notice.message
