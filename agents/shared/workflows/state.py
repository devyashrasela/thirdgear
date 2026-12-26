"""Typed per-conversation workflow state."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from shared.client.schemas import AvailabilitySlot
from shared.workflows.confirmation import PendingConfirmation


class ConversationState(BaseModel):
    """In-process memory for one active voice or Telegram conversation."""

    conversation_id: str
    actor_id: UUID | None = None
    intent: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    offered_slot_ids: list[str] = Field(default_factory=list)
    offered_slots: dict[str, AvailabilitySlot] = Field(default_factory=dict)
    pending_confirmation: PendingConfirmation | None = None
    committed_intent_ids: set[str] = Field(default_factory=set)
    # Action hash -> key of a write whose outcome is unknown, so repeating it cannot write twice.
    unresolved_keys: dict[str, str] = Field(default_factory=dict)

    def clear_pending(self) -> None:
        """Discard any pending confirmation on correction, timeout, or hangup."""
        self.pending_confirmation = None
        self.intent = None
        self.arguments.clear()

    def set_actor(self, actor_id: UUID | None) -> None:
        """Update actor and discard any pending action if identity changed."""
        if actor_id != self.actor_id:
            self.actor_id = actor_id
            self.clear_pending()
            self.offered_slot_ids.clear()
            self.offered_slots.clear()
            self.unresolved_keys.clear()
