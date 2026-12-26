"""Telegram notification lease claim, delivery, and acknowledgement worker."""

from shared.channels.events import Reply
from shared.client.api import ThirdGearClient
from shared.client.schemas import AckNotificationRequest
from telegram_bot.adapter import TelegramAdapter


class NotificationDeliveryWorker:
    """Claim leased notifications from backend and deliver via TelegramAdapter."""

    def __init__(self, client: ThirdGearClient, adapter: TelegramAdapter) -> None:
        self._client = client
        self._adapter = adapter
        self._delivered_dedupe_keys: set[str] = set()

    async def process_once(self) -> int:
        """Claim one batch, send each notification, and acknowledge outcome."""
        claimed = await self._client.claim_notifications()
        delivered_count = 0

        for item in claimed.items:
            if item.dedupe_key in self._delivered_dedupe_keys:
                await self._client.ack_notification(
                    item.id, AckNotificationRequest(status="delivered")
                )
                continue

            try:
                receipt = await self._adapter.send(
                    item.external_user_id, Reply(text=item.message)
                )
            except Exception as exc:
                await self._client.ack_notification(
                    item.id,
                    AckNotificationRequest(status="failed", detail=str(exc)),
                )
                continue

            if receipt.blocked:
                await self._client.ack_notification(
                    item.id,
                    AckNotificationRequest(status="blocked", detail="Recipient blocked bot."),
                )
            elif receipt.delivered:
                self._delivered_dedupe_keys.add(item.dedupe_key)
                await self._client.ack_notification(
                    item.id, AckNotificationRequest(status="delivered")
                )
                delivered_count += 1
            else:
                await self._client.ack_notification(
                    item.id,
                    AckNotificationRequest(status="failed", detail="Telegram send failed."),
                )

        return delivered_count
