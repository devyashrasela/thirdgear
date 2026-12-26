from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from test_d03_intake_channels import (
    InMemorySession,
    login_headers,
    make_client,
    seed_env,
)

from app.models import Code, Link, User

VOICE = {"X-Agent-Key": "voice-secret-key"}
TELEGRAM = {"X-Agent-Key": "telegram-secret-key"}


@pytest.fixture
def env():
    db = InMemorySession()
    seed_env(db)
    with make_client(db) as client:
        learner = login_headers(client, "aarav@firstgear.test", "learner-pass-1234")
        yield db, client, learner


def generate(client, learner, **body):
    res = client.post(
        "/api/v1/me/link-codes",
        json={"channel": "voice", **body},
        headers=learner,
    )
    assert res.status_code == 200, res.text
    return res.json()


def dial(client, code, external="+919800000001", headers=VOICE):
    return client.post(
        "/api/v1/agent/session",
        json={"external": external, "code": code},
        headers=headers,
    )


def wrong(code):
    return "000000" if code != "000000" else "111111"


def voice_codes(db):
    db.flush()
    return [c for c in db.tables[Code].values() if c.channel == "voice"]


@pytest.mark.parametrize(
    "validity,seconds",
    [
        (None, 30 * 86400),
        ("1h", 3600),
        ("1d", 86400),
        ("7d", 7 * 86400),
        ("90d", 90 * 86400),
        ("1y", 365 * 86400),
    ],
)
def test_validity_choices(env, validity, seconds):
    db, client, learner = env
    body = generate(client, learner, **({"validity": validity} if validity else {}))
    assert body["expires_in"] == seconds
    remaining = datetime.fromisoformat(body["expires_at"]) - datetime.now(timezone.utc)
    assert abs(remaining.total_seconds() - seconds) < 60


def test_never_expires_and_status_hides_the_code(env):
    db, client, learner = env
    body = generate(client, learner, validity="never")
    assert body["expires_at"] is None and body["expires_in"] is None
    status = client.get("/api/v1/me/channels", headers=learner).json()
    assert set(status["voice_code"]) == {"created_at", "expires_at"}
    assert status["voice_code"]["expires_at"] is None
    assert voice_codes(db)[0].digest == sha256(body["code"].encode()).hexdigest()
    assert dial(client, body["code"]).status_code == 200


def test_unknown_validity_is_rejected(env):
    _, client, learner = env
    res = client.post(
        "/api/v1/me/link-codes",
        json={"channel": "voice", "validity": "5m"},
        headers=learner,
    )
    assert res.status_code == 422


def test_code_is_reusable_and_replaced_by_a_new_one(env):
    db, client, learner = env
    first = generate(client, learner)["code"]
    assert dial(client, first).status_code == 200
    assert dial(client, first, "+919800000002").status_code == 200
    second = generate(client, learner)["code"]
    assert len(voice_codes(db)) == 1
    assert not db.tables[Link]
    if first != second:
        assert dial(client, first).status_code == 401
    assert dial(client, second).status_code == 200


def test_code_colliding_with_an_active_one_is_skipped(env, monkeypatch):
    db, client, learner = env
    db.add(
        Code(
            channel="voice",
            user_id="someone-else",
            digest=sha256(b"100001").hexdigest(),
            expires=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    draws = iter([1, 2])
    monkeypatch.setattr("app.routers.management.randbelow", lambda _: next(draws))
    assert generate(client, learner)["code"] == "100002"


def test_expired_code_never_works(env):
    db, client, learner = env
    code = generate(client, learner)["code"]
    voice_codes(db)[0].expires = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert dial(client, code).status_code == 401
    status = client.get("/api/v1/me/channels", headers=learner).json()
    assert status["voice_code"] is None


def test_revoke_without_a_link_and_with_one(env):
    db, client, learner = env
    code = generate(client, learner)["code"]
    assert client.delete("/api/v1/me/channels/voice", headers=learner).status_code == 200
    assert not voice_codes(db)
    assert dial(client, code).status_code == 401

    code = generate(client, learner)["code"]
    token = dial(client, code, "+919800000003").json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/me/billing", headers=auth).status_code == 200
    client.delete("/api/v1/me/channels/voice", headers=learner)
    assert client.get("/api/v1/me/billing", headers=auth).status_code == 401
    assert dial(client, code, "+919800000003").status_code == 401


def test_per_caller_limit(env):
    _, client, learner = env
    code = generate(client, learner)["code"]
    for _ in range(3):
        assert dial(client, wrong(code)).status_code == 401
    assert dial(client, code).status_code == 429
    assert dial(client, code, "+919800000009").status_code == 200


def test_channel_wide_failure_cap(env):
    _, client, learner = env
    code = generate(client, learner)["code"]
    for n in range(30):
        assert dial(client, wrong(code), f"caller-{n}").status_code == 401
    blocked = dial(client, code, "fresh-caller")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"


@pytest.mark.parametrize("change", [{"active": False}, {"role": "instructor"}])
def test_disabled_or_non_learner_gets_no_token(env, change):
    db, client, learner = env
    code = generate(client, learner)["code"]
    user = next(u for u in db.tables[User].values() if u.role == "learner")
    for key, value in change.items():
        setattr(user, key, value)
    res = dial(client, code)
    assert res.status_code == 403
    assert "access_token" not in res.json()
    assert not db.tables[Link]


def test_telegram_code_stays_short_lived_and_single_use(env):
    _, client, learner = env
    body = client.post(
        "/api/v1/me/link-codes",
        json={"channel": "telegram", "validity": "never"},
        headers=learner,
    ).json()
    assert body["expires_in"] == 300
    assert dial(client, body["code"], "tg_1", TELEGRAM).status_code == 200
    assert dial(client, body["code"], "tg_1", TELEGRAM).status_code == 401
