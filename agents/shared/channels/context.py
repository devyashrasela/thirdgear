"""Trusted per-turn RequestContext passed separately from LLM tool arguments."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class RequestContext(BaseModel):
    """Trusted channel, actor, and idempotency metadata outside model control."""

    channel: Literal["voice", "telegram", "whatsapp"]
    conversation_id: str
    intent_id: str
    bearer_token: str | None = None
    actor_id: UUID | None = None

    @property
    def verified(self) -> bool:
        """Return True only when a scoped bearer token has been issued for this session."""
        return bool(self.bearer_token)
