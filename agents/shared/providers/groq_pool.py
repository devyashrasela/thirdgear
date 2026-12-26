"""Groq API key parsing, round-robin selection, shared quota cooldown, and failover."""

import logging
import random
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")


class GroqError(Exception):
    """Base error for Groq key pool operations."""


class GroqConfigurationError(GroqError):
    """Raised when Groq keys are missing, invalid, or forbidden (403)."""


class GroqAllCoolingDownError(GroqError):
    """Raised when all healthy Groq keys are currently in cooldown."""

    def __init__(self, retry_after_seconds: float) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"All Groq keys are cooling down; retry after {retry_after_seconds:.1f}s."
        )


class GroqProviderHttpError(Exception):
    """Normalized HTTP error from a Groq provider call."""

    def __init__(
        self,
        *,
        status_code: int,
        message: str = "Groq request failed.",
        retry_after_seconds: float | None = None,
    ) -> None:
        self.status_code = status_code
        self.message = message
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"[{status_code}] {message}")


def parse_groq_api_keys(raw: str) -> tuple[str, ...]:
    """Split comma-separated keys, trim whitespace, drop empties, and deduplicate in order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return tuple(ordered)


@dataclass(frozen=True)
class KeySlot:
    """Immutable metadata for one configured Groq API key."""

    index: int
    api_key: str
    quota_group: str = "default"


class GroqKeyPool:
    """Thread-safe round-robin Groq key selector with cooldown and quarantine."""

    def __init__(
        self,
        raw_keys: str,
        *,
        quota_groups: Mapping[int, str] | None = None,
        default_cooldown_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        parsed = parse_groq_api_keys(raw_keys)
        if not parsed:
            raise GroqConfigurationError("GROQ_API_KEYS must contain at least one API key.")

        groups = quota_groups or {}
        self._slots: tuple[KeySlot, ...] = tuple(
            KeySlot(index=i, api_key=key, quota_group=groups.get(i, "default"))
            for i, key in enumerate(parsed)
        )
        self._default_cooldown = default_cooldown_seconds
        self._clock = clock
        self._sleep_fn = sleep_fn
        self._lock = threading.Lock()
        self._cursor = 0
        self._quarantined: set[int] = set()
        self._group_cooldown_until: dict[str, float] = {}

    @property
    def key_count(self) -> int:
        """Return total configured unique keys."""
        return len(self._slots)

    def healthy_key_count(self) -> int:
        """Return count of non-quarantined keys currently not cooling down."""
        now = self._clock()
        with self._lock:
            return sum(1 for slot in self._slots if self._is_slot_available(slot, now))

    def _is_slot_available(self, slot: KeySlot, now: float) -> bool:
        if slot.index in self._quarantined:
            return False
        cooldown_until = self._group_cooldown_until.get(slot.quota_group, 0.0)
        return now >= cooldown_until

    def acquire_slot(self) -> KeySlot:
        """Pick the next available key in round-robin order without performing I/O."""
        now = self._clock()
        with self._lock:
            total = len(self._slots)
            if len(self._quarantined) >= total:
                raise GroqConfigurationError("All configured Groq API keys are quarantined.")

            for offset in range(total):
                idx = (self._cursor + offset) % total
                slot = self._slots[idx]
                if self._is_slot_available(slot, now):
                    self._cursor = (idx + 1) % total
                    return slot

            remaining = [
                max(0.0, self._group_cooldown_until.get(slot.quota_group, now) - now)
                for slot in self._slots
                if slot.index not in self._quarantined
            ]
            raise GroqAllCoolingDownError(min(remaining) if remaining else self._default_cooldown)

    def mark_unauthorized(self, slot: KeySlot) -> None:
        """Quarantine a key after a 401 Unauthorized response."""
        with self._lock:
            self._quarantined.add(slot.index)

    def mark_rate_limited(self, slot: KeySlot, retry_after_seconds: float | None) -> None:
        """Cool down the key's quota group after a 429 response."""
        delay = (
            retry_after_seconds
            if retry_after_seconds is not None and retry_after_seconds > 0
            else self._default_cooldown
        )
        until = self._clock() + delay
        with self._lock:
            current = self._group_cooldown_until.get(slot.quota_group, 0.0)
            if until > current:
                self._group_cooldown_until[slot.quota_group] = until

    async def execute(
        self,
        call_fn: Callable[[KeySlot], Awaitable[T]],
        *,
        channel: str,
    ) -> T:
        """Run a Groq call with bounded rotation, quarantine, cooldowns, and 5xx single retry."""
        max_rotations = max(1, min(3, self.healthy_key_count() or 1))
        transient_retried = False

        for attempt in range(1, max_rotations + 1):
            slot = self.acquire_slot()
            started = self._clock()
            try:
                result = await call_fn(slot)
                elapsed_ms = int((self._clock() - started) * 1000)
                logger.info(
                    "groq_call channel=%s key_index=%d status=200 attempt=%d elapsed_ms=%d",
                    channel,
                    slot.index,
                    attempt,
                    elapsed_ms,
                )
                return result
            except GroqProviderHttpError as exc:
                elapsed_ms = int((self._clock() - started) * 1000)
                logger.warning(
                    "groq_call channel=%s key_index=%d status=%d attempt=%d elapsed_ms=%d",
                    channel,
                    slot.index,
                    exc.status_code,
                    attempt,
                    elapsed_ms,
                )
                if exc.status_code == 401:
                    self.mark_unauthorized(slot)
                    continue
                if exc.status_code == 429:
                    self.mark_rate_limited(slot, exc.retry_after_seconds)
                    if self.healthy_key_count() == 0:
                        self.acquire_slot()  # Raises GroqAllCoolingDownError with remaining delay.
                    continue
                if exc.status_code in (400, 403):
                    raise GroqConfigurationError(exc.message) from exc
                if exc.status_code >= 500 and not transient_retried:
                    transient_retried = True
                    if self._sleep_fn is not None:
                        await self._sleep_fn(random.uniform(0.05, 0.2))
                    return await call_fn(slot)
                raise
            except (TimeoutError, OSError) as exc:
                elapsed_ms = int((self._clock() - started) * 1000)
                logger.warning(
                    "groq_call channel=%s key_index=%d status=network_error attempt=%d elapsed_ms=%d",
                    channel,
                    slot.index,
                    attempt,
                    elapsed_ms,
                )
                if not transient_retried:
                    transient_retried = True
                    if self._sleep_fn is not None:
                        await self._sleep_fn(random.uniform(0.05, 0.2))
                    return await call_fn(slot)
                raise GroqError("Transient network error calling Groq.") from exc

        raise GroqConfigurationError("Exhausted Groq key rotation attempts.")
