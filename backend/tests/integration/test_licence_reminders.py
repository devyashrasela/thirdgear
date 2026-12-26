"""Learners and the office are told about licences that are running out or expired."""

from datetime import timedelta

import pytest

from app.core.settings import Settings
from app.jobs.reminders import enqueue_licence_alerts
from app.models import Booking, Entry, Learner, Link, Notice, now
from app.modules.notifications import email as mail
from app.modules.notifications.service import claim_notifications
from tests.integration.test_core_journey import login_headers
from tests.integration.test_gap_fixes import PASSWORD, account, add, at, day, school  # noqa: F401


def licence(db, learner_id: str, expires: int, stage: str = "learner_licence") -> Entry:
    return add(
        db,
        Entry(
            kind="licence",
            learner_id=learner_id,
            author="desk",
            data={
                "issued_on": str(day(expires - 180)),
                "eligible_on": str(day(expires - 150)),
                "expires_on": str(day(expires)),
                "stage": stage,
            },
        ),
    )


# Each alert day, the days between them, the day itself and long after it.
@pytest.mark.parametrize(
    ("expires", "level"),
    [(31, None), (30, "30d"), (19, "30d"), (7, "7d"), (3, "7d"), (1, "1d"), (0, "1d"),
     (-1, "expired"), (-90, "expired")],
)
def test_learner_licence_carries_its_reminder(school, expires, level):  # noqa: F811
    db, client, rows = school
    learner_id = rows["learner"].id
    licence(db, learner_id, expires)
    user = account(db, "learner", learner_id=learner_id)
    headers = login_headers(client, user.email, PASSWORD)
    (item,) = client.get("/api/v1/me/licence", headers=headers).json()["items"]
    assert (item["alert_level"], item["days_remaining"]) == (level, expires)


def test_passed_learners_are_not_reminded(school):  # noqa: F811
    db, client, rows = school
    licence(db, rows["learner"].id, -5, "passed")
    user = account(db, "learner", learner_id=rows["learner"].id)
    headers = login_headers(client, user.email, PASSWORD)
    (item,) = client.get("/api/v1/me/licence", headers=headers).json()["items"]
    assert item["alert_level"] is None
    assert client.get("/api/v1/licences/expiring", headers=rows["desk"]).json()["items"] == []
    assert not db.tables[Notice]


def test_office_view_lists_upcoming_first_and_queues_the_learner_notices(school):  # noqa: F811
    db, client, rows = school
    for offset in (-200, -3, 20, 4):
        learner = add(db, Learner(name=f"L{offset}", phone="+919800000009"))
        licence(db, learner.id, offset)
    for _ in range(2):
        items = client.get("/api/v1/licences/expiring", headers=rows["desk"]).json()["items"]
    # Old expiries must not push the ones still in time off the dashboard.
    assert [item["days_remaining"] for item in items] == [4, 20, -3, -200]
    # No Telegram worker or cron is needed for the notices to exist, and only once each.
    assert len(db.tables[Notice]) == 4


def test_expired_copy_asks_to_apply_again(school):  # noqa: F811
    db, _, rows = school
    licence(db, rows["learner"].id, -2)
    assert enqueue_licence_alerts(db) == 1
    assert enqueue_licence_alerts(db) == 0
    (notice,) = db.tables[Notice].values()
    assert "applying again" in notice.message and "test date" not in notice.message


def test_unlinked_notices_are_not_leased(school):  # noqa: F811
    db, _, rows = school
    notice = add(db, Notice(learner_id=rows["learner"].id, dedupe="x", message="m"))
    assert claim_notifications(db, recipients={}) == []
    assert notice.status == "pending"


def test_licence_email_survives_an_outage_while_still_current(school, monkeypatch):  # noqa: F811
    db, _, rows = school
    sent = []
    monkeypatch.setattr(mail, "send_email", lambda *args: sent.append(args[3]))
    account(db, "learner", learner_id=rows["learner"].id)
    case = licence(db, rows["learner"].id, 5)
    stale = f"licence:{case.id}:{case.data['expires_on']}:30d"
    add(db, Notice(learner_id=rows["learner"].id, dedupe=stale, message="outdated"))
    enqueue_licence_alerts(db)
    for notice in db.tables[Notice].values():
        notice.created_at = now() - timedelta(days=3)
    settings = Settings(_env_file=None, smtp_host="smtp.test", smtp_from="s@school.test")
    # The fake session lists no claimed scopes, so only one run is checked here.
    assert mail.send_due_emails(db, settings) == 1
    assert "outdated" not in sent[0]


def test_office_is_told_who_cannot_be_reached(school):  # noqa: F811
    db, client, rows = school
    licence(db, rows["learner"].id, 5)

    def unreached():
        (item,) = client.get("/api/v1/licences/expiring", headers=rows["desk"]).json()["items"]
        return item["no_outreach"]

    assert unreached()
    user = account(db, "learner", learner_id=rows["learner"].id)
    add(db, Link(channel="telegram", external="42", user_id=user.id))
    assert not unreached()


def save_licence(client, rows, **dates):
    body = {"learner_id": rows["learner"].id, **{k: str(v) for k, v in dates.items()}}
    return client.post("/api/v1/licences", headers=rows["desk"], json=body)


def test_licence_dates_are_validated(school):  # noqa: F811
    db, client, rows = school
    assert save_licence(client, rows, issued_on=day(1)).status_code == 422
    too_short = save_licence(client, rows, issued_on=day(-30), expires_on=day(-1))
    assert too_short.status_code == 422 and too_short.json()["error"]["code"] == "INVALID_DATE"
    one_day = save_licence(client, rows, issued_on=day(-30), expires_on=day(0))
    assert one_day.status_code == 200
    assert one_day.json()["data"]["expires_on"] == one_day.json()["data"]["eligible_on"]
    first = save_licence(client, rows, issued_on=day(-60), expires_on=day(100))
    assert first.json()["data"]["expires_on"] == str(day(100))
    assert save_licence(client, rows, issued_on=day(-59)).status_code == 200
    (case,) = db.tables[Entry].values()

    booking = add(db, Booking(learner_id=rows["learner"].id, starts_at=at(10), ends_at=at(10, 8)))
    attempt = {"licence_id": case.id, "booking_id": booking.id, "result": "pending"}
    add(db, Entry(kind="attempt", learner_id=rows["learner"].id, author="desk", data=attempt))
    res = save_licence(client, rows, issued_on=day(-59), expires_on=day(5))
    assert res.status_code == 409 and res.json()["error"]["code"] == "TEST_DATE"

    case.data = {**case.data, "stage": "passed"}
    res = save_licence(client, rows, issued_on=day(-50))
    assert res.status_code == 409 and res.json()["error"]["code"] == "TEST_PASSED"


def test_dashboard_lists_the_same_licences_as_the_expiry_view(school):  # noqa: F811
    db, client, rows = school
    due = licence(db, rows["learner"].id, 5)
    other = add(db, Learner(name="Ravi", phone="+919800000009"))
    licence(db, other.id, -5, "passed")
    add(db, Entry(kind="licence", learner_id=other.id, author="desk", data={}))
    res = client.get("/api/v1/dashboard", headers=rows["desk"])
    assert [item["id"] for item in res.json()["expiring_licences"]] == [due.id]


def test_intake_reports_a_licence_date_it_did_not_save(school):  # noqa: F811
    db, client, rows = school
    licence(db, rows["learner"].id, 100)
    body = {
        "name": "Asha",
        "phone": "+919800000001",
        "course_id": rows["course"].id,
        "consent": True,
        "learner_licence_issued_on": str(day(-10)),
    }
    headers = {**rows["desk"], "Idempotency-Key": "intake-licence"}
    res = client.post("/api/v1/enquiries", json=body, headers=headers)
    assert res.status_code == 201
    assert "was not saved" in res.json()["licence_note"]
