"""MessagingAdapter protocol separating channel SDKs from shared workflows."""

from typing import Any, Protocol

from shared.channels.events import DeliveryReceipt, IncomingEvent, Reply


class MessagingAdapter(Protocol):
    """Adapter interface for Telegram (and future WhatsApp) channels."""

    def normalize(self, update: Any) -> IncomingEvent | None:
        """Convert a raw channel update into an IncomingEvent, or None if ignored."""
        ...

    async def send(self, recipient: str, reply: Reply) -> DeliveryReceipt:
        """Deliver a Reply to the channel recipient."""
        ...

    async def acknowledge(self, event: IncomingEvent) -> None:
        """Acknowledge or mark an inbound event as processed."""
        ...
