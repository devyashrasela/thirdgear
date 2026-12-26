from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

from app.core.settings import Settings
from app.models import Action, Notice, User, now
from app.modules.notifications import email as mail


class FakeSession:
    def __init__(self, users, notices, bookings=()):
        self.rows = {User: list(users), Notice: list(notices), Action: []}
        self.bookings = {b.id: b for b in bookings}

    def scalars(self, stmt):
        model = stmt.column_descriptions[0]["entity"]
        if stmt.column_descriptions[0]["name"] == "scope":
            return [a.scope for a in self.rows[Action]]
        return list(self.rows.get(model, []))

    def get(self, _model, identifier):
        return self.bookings.get(identifier)

    def add(self, row):
        self.rows[Action].append(row)

    def delete(self, row):
        self.rows[Action].remove(row)

    def commit(self):
        pass


def world():
    booking = SimpleNamespace(
        id=str(uuid4()), status="scheduled", version=1, starts_at=now() + timedelta(hours=5)
    )
    user = SimpleNamespace(learner_id="l1", email="learner@example.test", active=True)

    def notice(dedupe, age=timedelta()):
        return SimpleNamespace(
            id=str(uuid4()),
            learner_id="l1",
            dedupe=dedupe,
            message="Reminder",
            created_at=now() - age,
        )

    db = FakeSession(
        [user],
        [
            notice(f"reminder:{booking.id}:1"),
            notice(f"reminder:{booking.id}:0"),  # the lesson has moved since
            notice("licence:x:2030-01-01:7", age=timedelta(days=3)),  # too old
            notice(f"{booking.id}:1:scheduled"),  # booked, or moved to this time
            notice(f"{booking.id}:0:scheduled"),  # the time before that move
            notice(f"{booking.id}:1:complete"),  # nothing to tell the learner
        ],
        [booking],
    )
    return db


CONFIGURED = Settings(
    _env_file=None, smtp_host="smtp.example.test", smtp_from="school@example.test"
)


def test_unconfigured_email_is_a_no_op(monkeypatch):
    monkeypatch.setattr(mail, "send_email", lambda *a: (_ for _ in ()).throw(AssertionError))
    assert mail.send_due_emails(world(), Settings(_env_file=None, smtp_host="")) == 0


def test_only_current_reminders_and_changes_are_sent_once(monkeypatch):
    sent = []
    monkeypatch.setattr(mail, "send_email", lambda _s, to, *_: sent.append(to))
    db = world()
    assert mail.send_due_emails(db, CONFIGURED) == 2
    assert mail.send_due_emails(db, CONFIGURED) == 0
    assert sent == ["learner@example.test"] * 2


def test_a_failed_send_is_retried(monkeypatch):
    def fail(*_):
        raise OSError("down")

    db = world()
    monkeypatch.setattr(mail, "send_email", fail)
    assert mail.send_due_emails(db, CONFIGURED) == 0
    monkeypatch.setattr(mail, "send_email", lambda *_: None)
    assert mail.send_due_emails(db, CONFIGURED) == 2


def test_message_goes_out_over_starttls(monkeypatch):
    calls = []

    class Server:
        def __init__(self, host, port, timeout):
            calls.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def starttls(self):
            calls.append("tls")

        def send_message(self, message):
            calls.append(message["To"])

    monkeypatch.setattr(mail.smtplib, "SMTP", Server)
    mail.send_email(CONFIGURED, "a@example.test", "s", "b")
    assert calls == [("smtp.example.test", 587), "tls", "a@example.test"]
