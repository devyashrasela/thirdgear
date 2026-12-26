"""Automatic booking against the stored records and the HTTP API."""

from datetime import datetime, time, timedelta

from app.models import Booking, Entry, Notice
from app.modules.scheduling.auto import (
    SchedulerSettings,
    last_due,
    run_if_due,
    run_schedule,
)
from app.modules.scheduling.rules import IST
from tests.integration.test_gap_fixes import (  # noqa: F401
    account,
    add,
    enrolment,
    entries,
    login_headers,
    school,
)

# A Sunday evening well ahead of today, so API calls still see the lessons as upcoming.
NOW = datetime(2030, 1, 6, 17, 0, tzinfo=IST)


def opted_in(db, rows, **changes):
    wish = {
        "days": [0, 2, 4],
        "time_from": "07:00",
        "time_to": "09:00",
        "lessons_per_week": 3,
        "woman_instructor": False,
        "auto_schedule": True,
        **changes,
    }
    add(db, Entry(kind="schedule_preference", learner_id=rows["learner"].id, author="x", data=wish))


def lessons(db) -> list[Booking]:
    db.flush()
    return sorted(db.tables[Booking].values(), key=lambda b: b.starts_at)


def run(db, **changes):
    report = run_schedule(db, trigger="manual", author="desk", clock_now=NOW, **changes)
    db.commit()
    return report


def test_preview_writes_nothing_then_a_run_books_once(school):  # noqa: F811
    db, _, rows = school
    enrolment(db, rows)
    opted_in(db, rows)
    assert run(db, preview=True)["booked"] == 3
    assert lessons(db) == []
    report = run(db)
    assert report["booked"] == 3 and report["unreachable"] == ["Asha"]
    assert [b.starts_at.astimezone(IST).weekday() for b in lessons(db)] == [0, 2, 4]
    notices = [n for n in db.tables[Notice].values()]
    assert len(notices) == 1 and "3 driving lesson(s)" in notices[0].message
    assert run(db)["booked"] == 0


def test_only_opted_in_learners_and_a_cancelled_day_stays_cancelled(school):  # noqa: F811
    db, _, rows = school
    enrolment(db, rows)
    report = run(db)
    assert report["booked"] == 0
    assert report["not_set_up"][0]["reason"] == "No lesson times saved."
    opted_in(db, rows)
    run(db)
    lessons(db)[0].status = "cancelled"
    assert run(db)["booked"] == 0


def test_an_automatic_lesson_is_free_to_cancel_for_a_day(school):  # noqa: F811
    db, client, rows = school
    enrolment(db, rows)
    opted_in(db, rows)
    run_schedule(db, trigger="manual", author="desk")
    first = lessons(db)[0]
    # Bring it inside the three-hour window, where a chosen lesson would count.
    first.starts_at = datetime.now(IST) + timedelta(hours=1)
    first.ends_at = first.starts_at + timedelta(minutes=45)
    path = f"/api/v1/bookings/{first.id}"
    assert client.get(path, headers=rows["desk"]).json()["credit_cost"] == 0
    marker = next(e for e in entries(db, "auto_booking") if e.data["booking_id"] == first.id)
    marker.data = {**marker.data, "until": datetime.now(IST).isoformat()}
    assert client.get(path, headers=rows["desk"]).json()["credit_cost"] == 1


def test_weekly_run_happens_once_and_not_when_stale(school):  # noqa: F811
    db, _, rows = school
    enrolment(db, rows)
    opted_in(db, rows)
    sunday = datetime.combine(NOW.date(), time(18, 5), IST)
    assert last_due(SchedulerSettings(), sunday).hour == 18
    assert run_if_due(db, clock_now=sunday + timedelta(days=3)) is None
    assert run_if_due(db, clock_now=sunday)["booked"] == 3
    # Records are stamped with today's clock, so make this one look as if it ran then.
    entries(db, "schedule_run")[0].created_at = sunday
    assert run_if_due(db, clock_now=sunday + timedelta(minutes=1)) is None


def test_office_settings_preview_and_run(school):  # noqa: F811
    db, client, rows = school
    enrolment(db, rows)
    opted_in(db, rows, days=[0, 1, 2, 3, 4, 5, 6])
    desk = rows["desk"]
    body = client.get("/api/v1/schedule/settings", headers=desk).json()
    assert body["weekday"] == 6
    changed = client.put(
        "/api/v1/schedule/settings", json={**body, "horizon_days": 14}, headers=desk
    )
    assert changed.status_code == 200, changed.text
    bad = client.put("/api/v1/schedule/settings", json={**body, "run_at": "25:00"}, headers=desk)
    assert bad.status_code == 422
    assert client.post("/api/v1/schedule/preview", headers=desk).json()["booked"] >= 3
    res = client.post("/api/v1/schedule/runs", headers={**desk, "Idempotency-Key": "r1"})
    assert res.status_code == 201, res.text
    again = client.post("/api/v1/schedule/runs", headers={**desk, "Idempotency-Key": "r1"})
    assert again.json()["booked"] == res.json()["booked"] == len(lessons(db))
    assert client.get("/api/v1/schedule/runs", headers=desk).json()["items"]
    teacher = account(db, "instructor")
    headers = login_headers(client, teacher.email, "test-pass-1234")
    assert client.post("/api/v1/schedule/preview", headers=headers).status_code == 403


def test_a_rerun_repairs_lessons_left_without_an_instructor(school):  # noqa: F811
    db, client, rows = school
    enrolment(db, rows)
    opted_in(db, rows, pickup=True)
    rows["man"].user_id = account(db, "instructor").id
    rows["woman"].user_id = account(db, "instructor").id
    run(db)
    first = lessons(db)[0]
    assert first.pickup_requested
    when, stand_in = first.starts_at, first.instructor_id
    away = "man" if stand_in == rows["man"].id else "woman"
    cover = "woman" if away == "man" else "man"
    rows[away].gender = "unspecified"
    add(
        db,
        Entry(
            kind="absence",
            instructor_id=rows[away].id,
            author="x",
            data={"date": str(when.astimezone(IST).date())},
        ),
    )
    first.status = "needs_reassignment"
    assert len(run(db, preview=True)["repaired"]) == 1
    assert first.status == "needs_reassignment"
    report = run(db)
    assert len(report["repaired"]) == 1 and report["not_repaired"] == []
    assert (first.status, first.instructor_id, first.starts_at) == (
        "scheduled",
        rows[cover].id,
        when,
    )
    told = [e.data["to"] for e in entries(db, "staff_alert")]
    assert rows[cover].user_id in told


def test_calendar_filters_and_everyone_is_told_of_changes(school):  # noqa: F811
    db, client, rows = school
    en = enrolment(db, rows)
    rows["man"].user_id = account(db, "instructor").id
    rows["woman"].user_id = account(db, "instructor").id
    desk = rows["desk"]
    day = str((datetime.now(IST) + timedelta(days=2)).date())
    found = client.get(
        "/api/v1/availability",
        params={"enrollment_id": en.id, "date": day, "instructor_id": rows["woman"].id},
        headers=desk,
    ).json()["slots"]
    assert {s["instructor_name"] for s in found} == {"Priya"}
    booked = client.post(
        "/api/v1/bookings",
        json={"enrollment_id": en.id, "slot_id": found[0]["slot_id"]},
        headers={**desk, "Idempotency-Key": "b1"},
    ).json()
    alerts = entries(db, "staff_alert")
    assert [e.data["to"] for e in alerts] == [rows["woman"].user_id]
    assert "Asha" not in alerts[0].data["message"]

    learner = account(db, "learner", learner_id=rows["learner"].id)
    mine = login_headers(client, learner.email, "test-pass-1234")
    slots = client.get(
        f"/api/v1/bookings/{booked['id']}/slots",
        params={"date": day, "instructor_id": rows["man"].id},
        headers=desk,
    ).json()["slots"]
    moved = client.post(
        f"/api/v1/bookings/{booked['id']}/reschedule",
        json={"expected_version": 1, "slot_id": slots[-1]["slot_id"]},
        headers={**mine, "Idempotency-Key": "m1"},
    )
    assert moved.status_code == 200, moved.text
    told = {e.data["to"] for e in entries(db, "staff_alert") if "Moved" in e.data["message"]}
    assert {rows["man"].user_id, rows["woman"].user_id} < told and len(told) == 3

    def shown(headers=desk, **params):
        res = client.get("/api/v1/schedule", params=params, headers=headers)
        assert res.status_code == 200, res.text
        return res.json()

    assert len(shown(start=day, end=day)["items"]) == 1
    assert shown(start=day, end=day, instructor_id=rows["woman"].id)["items"] == []
    assert shown(start=day, end=day, learner_id="nobody")["items"] == []
    later = str((datetime.now(IST) + timedelta(days=9)).date())
    assert shown(start=later, end=later) == {"items": [], "leave": []}
    assert "leave" not in shown(headers=mine, start=day, end=day)


WISH = {
    "days": [0, 1, 2, 3, 4, 5],
    "time_from": "07:00",
    "time_to": "12:00",
    "lessons_per_week": 3,
    "auto_schedule": True,
}


def test_saving_lesson_times_books_a_new_learner_at_once(school):  # noqa: F811
    db, client, rows = school
    enrolment(db, rows)
    user = account(db, "learner", learner_id=rows["learner"].id)
    headers = login_headers(client, user.email, "test-pass-1234")
    res = client.put("/api/v1/me/preferences", json=WISH, headers=headers).json()["schedule"]
    assert res["status"] == "booked"
    assert res["booked"] == len(res["lessons"]) == len(lessons(db)) >= 3
    again = client.put("/api/v1/me/preferences", json=WISH, headers=headers).json()["schedule"]
    assert again["status"] == "up_to_date" and again["booked"] == 0


def test_enrolling_books_when_the_times_came_first(school):  # noqa: F811
    db, client, rows = school
    learner, desk = rows["learner"].id, rows["desk"]
    saved = client.put(f"/api/v1/learners/{learner}/preferences", json=WISH, headers=desk)
    assert saved.json()["schedule"]["status"] == "no_lessons_left"
    res = client.post(
        f"/api/v1/learners/{learner}/enrol", json={"course_id": rows["course"].id}, headers=desk
    )
    assert res.status_code == 201 and res.json()["schedule"]["status"] == "booked"
    assert lessons(db)


def test_the_reason_is_given_when_nothing_is_booked(school):  # noqa: F811
    db, client, rows = school
    enrolment(db, rows)
    path, desk = f"/api/v1/learners/{rows['learner'].id}/preferences", rows["desk"]

    def outcome(**changes):
        res = client.put(path, json={**WISH, **changes}, headers=desk)
        assert res.status_code == 200, res.text
        return res.json()["schedule"]

    assert outcome(auto_schedule=False)["status"] == "opted_out"
    sunday = outcome(days=[6], lessons_per_week=1)
    assert sunday["status"] == "closed_days" and sunday["closed_days"] == [6]
    for name in ("man", "woman"):
        rows[name].shifts = [["15:00", "20:00"]]
    full = outcome()
    assert full["status"] == "full" and full["reason"] == "No instructor works at those times."
    assert full["suggestion"]
    client.put("/api/v1/schedule/settings", json={"book_new_learners": False}, headers=desk)
    assert outcome()["status"] == "switched_off"
    assert not lessons(db)


def test_times_are_kept_when_booking_fails(school, monkeypatch):  # noqa: F811
    db, client, rows = school
    enrolment(db, rows)

    def broken(*_args, **_kwargs):
        raise RuntimeError("no database")

    monkeypatch.setattr("app.modules.scheduling.auto.run_schedule", broken)
    path = f"/api/v1/learners/{rows['learner'].id}/preferences"
    res = client.put(path, json=WISH, headers=rows["desk"])
    assert res.status_code == 200 and res.json()["schedule"]["status"] == "failed"
    assert client.get(path, headers=rows["desk"]).json()["preferences"]["days"] == WISH["days"]
