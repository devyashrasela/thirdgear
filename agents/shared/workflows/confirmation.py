"""Confirmation binding to actor, exact action, version, and 2-minute expiry."""

import hashlib
import json
import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

from pydantic import BaseModel

CONFIRMATION_TTL_SECONDS = 120.0


class ConfirmationError(Exception):
    """Raised when a confirmation is missing, expired, or mismatched."""


def compute_action_hash(action: str, arguments: dict[str, Any]) -> str:
    """Compute a deterministic hash for an exact proposed action and arguments."""
    encoded = json.dumps({"action": action, "arguments": arguments}, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class PendingConfirmation(BaseModel):
    """Explicit confirmation proposal bound to actor, action hash, version, and TTL."""

    token: str
    actor_id: UUID | None = None
    action: str
    action_hash: str
    expected_version: int | None = None
    idempotency_key: str
    expires_at: float

    @classmethod
    def create(
        cls,
        *,
        token: str,
        actor_id: UUID | None,
        action: str,
        arguments: dict[str, Any],
        idempotency_key: str,
        expected_version: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        ttl_seconds: float = CONFIRMATION_TTL_SECONDS,
    ) -> "PendingConfirmation":
        """Create a new PendingConfirmation bound for 2 minutes by default."""
        return cls(
            token=token,
            actor_id=actor_id,
            action=action,
            action_hash=compute_action_hash(action, arguments),
            expected_version=expected_version,
            idempotency_key=idempotency_key,
            expires_at=clock() + ttl_seconds,
        )

    def validate_for(
        self,
        *,
        actor_id: UUID | None,
        action: str,
        arguments: dict[str, Any],
        token: str | None = None,
        expected_version: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Raise ConfirmationError if expired or any bound field changed."""
        if clock() >= self.expires_at:
            raise ConfirmationError("Confirmation expired; please review and confirm again.")
        if token is not None and token != self.token:
            raise ConfirmationError("Confirmation token does not match the pending action.")
        if actor_id != self.actor_id:
            raise ConfirmationError("Identity changed; pending confirmation discarded.")
        if expected_version is not None and expected_version != self.expected_version:
            raise ConfirmationError("Booking version changed; please refresh and confirm again.")
        if compute_action_hash(action, arguments) != self.action_hash:
            raise ConfirmationError("Action details changed; a new confirmation is required.")
