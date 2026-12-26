"""Tests for Groq key parsing, round-robin rotation, cooldowns, and failure handling."""

import asyncio
import logging

import pytest

from shared.providers.groq_pool import (
    GroqAllCoolingDownError,
    GroqConfigurationError,
    GroqKeyPool,
    GroqProviderHttpError,
    parse_groq_api_keys,
)


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_parse_groq_api_keys_trims_and_deduplicates_in_order() -> None:
    assert parse_groq_api_keys(" key_a , , key_b,key_a , key_c ") == (
        "key_a",
        "key_b",
        "key_c",
    )
    assert parse_groq_api_keys(" , , ") == ()


def test_zero_keys_refuses_to_start() -> None:
    with pytest.raises(GroqConfigurationError):
        GroqKeyPool(" , ")


def test_round_robin_order_and_secret_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    pool = GroqKeyPool("secret_k1,secret_k2,secret_k3")
    used_indices: list[int] = []

    async def call_fn(slot) -> str:
        used_indices.append(slot.index)
        return "ok"

    async def run() -> None:
        for _ in range(4):
            assert await pool.execute(call_fn, channel="voice") == "ok"

    asyncio.run(run())
    assert used_indices == [0, 1, 2, 0]
    assert "secret_k1" not in caplog.text
    assert "secret_k2" not in caplog.text
    assert "secret_k3" not in caplog.text
    assert "key_index=0" in caplog.text


def test_429_cools_down_shared_quota_group_and_recovers_after_expiry() -> None:
    clock = FakeClock()
    pool = GroqKeyPool("k1,k2", default_cooldown_seconds=15.0, clock=clock)

    async def rate_limited(slot) -> str:
        raise GroqProviderHttpError(status_code=429, retry_after_seconds=10.0)

    async def ok(slot) -> str:
        return f"ok-{slot.index}"

    async def run() -> None:
        with pytest.raises(GroqAllCoolingDownError) as exc_info:
            await pool.execute(rate_limited, channel="telegram")
        assert exc_info.value.retry_after_seconds == pytest.approx(10.0)
        assert pool.healthy_key_count() == 0

        clock.advance(10.1)
        assert pool.healthy_key_count() == 2
        assert await pool.execute(ok, channel="telegram") == "ok-1"

    asyncio.run(run())


def test_401_quarantines_bad_key_and_fails_over() -> None:
    pool = GroqKeyPool("bad_key,good_key")
    seen: list[int] = []

    async def call_fn(slot) -> str:
        seen.append(slot.index)
        if slot.index == 0:
            raise GroqProviderHttpError(status_code=401, message="Invalid API key")
        return "recovered"

    async def run() -> None:
        assert await pool.execute(call_fn, channel="voice") == "recovered"
        assert seen == [0, 1]
        assert pool.healthy_key_count() == 1

    asyncio.run(run())


def test_403_stops_immediately_without_rotation() -> None:
    pool = GroqKeyPool("k1,k2")
    calls = 0

    async def call_fn(slot) -> str:
        nonlocal calls
        calls += 1
        raise GroqProviderHttpError(status_code=403, message="Forbidden")

    async def run() -> None:
        with pytest.raises(GroqConfigurationError):
            await pool.execute(call_fn, channel="telegram")

    asyncio.run(run())
    assert calls == 1


def test_5xx_retries_once_then_succeeds() -> None:
    pool = GroqKeyPool("k1")
    calls = 0

    async def call_fn(slot) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise GroqProviderHttpError(status_code=503, message="Upstream busy")
        return "ok-after-retry"

    async def run() -> None:
        assert await pool.execute(call_fn, channel="voice") == "ok-after-retry"

    asyncio.run(run())
    assert calls == 2
