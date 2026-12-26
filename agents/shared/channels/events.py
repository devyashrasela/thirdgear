"""Telegram-only normalized incoming and outgoing message models."""

from typing import Literal

from pydantic import BaseModel, Field


class IncomingEvent(BaseModel):
    """Normalized inbound message or callback event from Telegram."""

    channel: Literal["telegram"] = "telegram"
    external_user_id: str = Field(min_length=1)
    conversation_id: str = Field(min_length=1)
    event_id: str = Field(min_length=1)
    text: str = ""
    action_token: str | None = None


class Reply(BaseModel):
    """Normalized outbound reply with optional button choices."""

    text: str
    choices: list[tuple[str, str]] = Field(default_factory=list)


class DeliveryReceipt(BaseModel):
    """Outcome of sending a Reply through Telegram."""

    event_id: str
    delivered: bool
    blocked: bool = False
