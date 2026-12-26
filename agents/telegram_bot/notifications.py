"""Telegram notification lease claim, delivery, and acknowledgement worker."""

import logging

from shared.channels.events import Reply
from shared.client.api import ThirdGearClient
from telegram_bot.adapter import TelegramAdapter

logger = logging.getLogger(__name__)


class NotificationDeliveryWorker:
    """Claim leased notifications from backend and deliver via TelegramAdapter."""

    def __init__(self, client: ThirdGearClient, adapter: TelegramAdapter) -> None:
        self._client = client
        self._adapter = adapter
        self._delivered_dedupe_keys: set[str] = set()

    async def process_once(self) -> int:
        """Claim one batch, send each notification, and acknowledge on delivery."""
        claimed = await self._client.claim_notifications()
        delivered_count = 0

        for item in claimed.items:
            if item.external is None:
                logger.debug("telegram_recipient_missing id=%s", item.id)
                continue
            if item.external in self._adapter.blocked:
                continue  # Stays unsent until that user writes to the bot again.
            dedupe_key = item.dedupe or f"notif:{item.id}"
            if dedupe_key in self._delivered_dedupe_keys:
                await self._client.ack_notification(item.id)
                continue

            try:
                receipt = await self._adapter.send(item.external, Reply(text=item.message))
            except Exception as exc:
                logger.warning("telegram_send_failed id=%s err=%s", item.id, type(exc).__name__)
                continue  # The lease expires and the notice is retried.

            if receipt.blocked:
                logger.warning("telegram_recipient_blocked id=%s", item.id)
                await self._client.ack_notification(item.id, delivered=False)
                continue

            if receipt.delivered:
                self._delivered_dedupe_keys.add(dedupe_key)
                await self._client.ack_notification(item.id)
                delivered_count += 1

        return delivered_count
