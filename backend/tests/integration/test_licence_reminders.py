"""Learners and the office are told about licences that are running out or expired."""

import pytest

from app.models import Entry, Learner, Notice
from tests.integration.test_core_journey import login_headers
from tests.integration.test_gap_fixes import PASSWORD, account, add, day, school  # noqa: F401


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
