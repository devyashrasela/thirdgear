"""Saved lesson times and instructor choice, and leave over several days."""

import pytest
from pydantic import ValidationError

from app.models import Booking, Entry
from app.modules.scheduling.preferences import LessonPreferences, get_preferences
from tests.integration.test_gap_fixes import (  # noqa: F401
    account,
    add,
    at,
    day,
    enrolment,
    entries,
    login_headers,
    school,
)

CHOICE = {
    "days": [4, 0, 2],
    "time_from": "07:00",
    "time_to": "09:00",
    "lessons_per_week": 3,
    "woman_instructor": True,
    "auto_schedule": True,
}


@pytest.mark.parametrize(
    "bad",
    [
        {"days": [7]},
        {"time_from": "05:00"},
        {"time_to": "21:00"},
        {"time_from": "07:00", "time_to": "07:30"},
        {"time_from": "7am"},
        {"days": [0], "lessons_per_week": 2},
        {"auto_schedule": True, "days": []},
    ],
)
def test_unusable_choices_are_refused(bad):
    with pytest.raises(ValidationError):
        LessonPreferences(**bad)


def test_office_saves_one_record_and_instructors_cannot(school):  # noqa: F811
    db, client, rows = school
    path = f"/api/v1/learners/{rows['learner'].id}/preferences"
    assert client.get(path, headers=rows["desk"]).json() == {"preferences": None}
    assert client.put(path, json=CHOICE, headers=rows["desk"]).status_code == 200
    again = client.put(path, json={**CHOICE, "time_to": "10:00"}, headers=rows["desk"])
    assert again.json()["preferences"]["days"] == [0, 2, 4]
    assert len(entries(db, "schedule_preference")) == 1
    teacher = account(db, "instructor")
    headers = login_headers(client, teacher.email, "test-pass-1234")
    assert client.get(path, headers=headers).status_code == 403


def test_a_learner_manages_only_their_own(school):  # noqa: F811
    db, client, rows = school
    user = account(db, "learner", learner_id=rows["learner"].id)
    headers = login_headers(client, user.email, "test-pass-1234")
    assert client.put("/api/v1/me/preferences", json=CHOICE, headers=headers).status_code == 200
    assert client.get("/api/v1/me/preferences", headers=headers).json()["preferences"]["auto_schedule"]
    other = f"/api/v1/learners/{rows['learner'].id}/preferences"
    assert client.put(other, json=CHOICE, headers=headers).status_code == 403


def test_slot_search_uses_the_saved_instructor_choice(school):  # noqa: F811
    db, client, rows = school
    en = enrolment(db, rows)
    path = f"/api/v1/availability?enrollment_id={en.id}&date={day(3)}"
    names = lambda res: {slot["instructor_name"] for slot in res.json()["slots"]}  # noqa: E731
    # Nothing booked for them, so no usual instructor sways the search.
    client.put(
        f"/api/v1/learners/{rows['learner'].id}/preferences",
        json={**CHOICE, "auto_schedule": False},
        headers=rows["desk"],
    )
    saved = client.get(path, headers=rows["desk"])
    assert saved.json()["woman_only"] and names(saved) == {"Priya"}
    lifted = client.get(path + "&preference=any", headers=rows["desk"])
    assert not lifted.json()["woman_only"] and "Arun" in names(lifted)


def test_intake_saves_the_times_given(school):  # noqa: F811
    db, client, rows = school
    res = client.post(
        "/api/v1/enquiries",
        headers={**rows["desk"], "Idempotency-Key": "intake-1"},
        json={
            "name": "Ravi",
            "phone": "9812345678",
            "course_id": rows["course"].id,
            "consent": True,
            "preferences": CHOICE,
        },
    )
    assert res.status_code == 201, res.text
    assert get_preferences(db, res.json()["learner_id"])["time_from"] == "07:00"


def test_leave_over_several_days_covers_each_lesson(school):  # noqa: F811
    db, client, rows = school
    en = enrolment(db, rows)
    lessons = [
        add(
            db,
            Booking(
                learner_id=rows["learner"].id,
                enrollment_id=en.id,
                instructor_id=rows["man"].id,
                vehicle_id=rows["car"].id,
                starts_at=at(offset),
                ends_at=at(offset, 8),
            ),
        )
        for offset in (3, 5, 9)
    ]
    path = f"/api/v1/instructors/{rows['man'].id}/absences?date={day(3)}&until={day(5)}"
    res = client.post(path, headers=rows["desk"])
    assert res.json() == {"status": "recorded", "reassigned": 2, "needs_reassignment": 0}
    assert [row.instructor_id == rows["woman"].id for row in lessons] == [True, True, False]
    assert len([e for e in db.tables[Entry].values() if e.kind == "absence"]) == 3
    backwards = f"/api/v1/instructors/{rows['man'].id}/absences?date={day(5)}&until={day(3)}"
    assert client.post(backwards, headers=rows["desk"]).status_code == 422
