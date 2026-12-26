"""Telegram Bot API adapter and deterministic command handlers."""

from collections.abc import Awaitable, Callable
from typing import Any

from shared.channels.events import DeliveryReceipt, IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.tools.catalogue import format_courses_menu, list_courses

SendCallable = Callable[[str, str, list[tuple[str, str]]], Awaitable[bool]]


class TelegramAdapter:
    """Normalize private Telegram updates, deduplicate update IDs, and deliver replies."""

    def __init__(self, *, send_fn: SendCallable | None = None) -> None:
        self._send_fn = send_fn
        self._seen_update_ids: set[int] = set()

    def normalize(self, update: dict[str, Any]) -> IncomingEvent | None:
        """Convert a raw Telegram Update dict into IncomingEvent, ignoring groups/duplicates."""
        update_id = update.get("update_id")
        if not isinstance(update_id, int) or update_id in self._seen_update_ids:
            return None

        message = update.get("message")
        callback = update.get("callback_query")

        if isinstance(message, dict):
            chat = message.get("chat") or {}
            if chat.get("type") != "private":
                return None
            sender = message.get("from") or {}
            user_id = sender.get("id") or chat.get("id")
            if user_id is None:
                return None
            self._seen_update_ids.add(update_id)
            return IncomingEvent(
                channel="telegram",
                external_user_id=str(user_id),
                conversation_id=str(chat["id"]),
                event_id=str(update_id),
                text=(message.get("text") or "").strip(),
            )

        if isinstance(callback, dict):
            cb_message = callback.get("message") or {}
            chat = cb_message.get("chat") or {}
            if chat.get("type") != "private":
                return None
            sender = callback.get("from") or {}
            user_id = sender.get("id") or chat.get("id")
            if user_id is None:
                return None
            self._seen_update_ids.add(update_id)
            return IncomingEvent(
                channel="telegram",
                external_user_id=str(user_id),
                conversation_id=str(chat["id"]),
                event_id=str(update_id),
                action_token=callback.get("data"),
            )

        return None

    async def send(self, recipient: str, reply: Reply) -> DeliveryReceipt:
        """Send a Reply to a Telegram chat ID."""
        if self._send_fn is None:
            return DeliveryReceipt(event_id="local", delivered=True)
        delivered = await self._send_fn(recipient, reply.text, reply.choices)
        return DeliveryReceipt(event_id="telegram", delivered=delivered)

    async def acknowledge(self, event: IncomingEvent) -> None:
        """Mark a normalized Telegram update as acknowledged."""
        return None


async def handle_telegram_event(event: IncomingEvent, client: ThirdGearClient) -> Reply:
    """Handle deterministic Telegram commands using shared backend tools."""
    command = event.text.split()[0].lower() if event.text else ""

    if command in ("/start", "/help"):
        return Reply(
            text=(
                "Welcome to ThirdGear Driving School.\n"
                "Commands:\n"
                "/courses - View available courses and fees\n"
                "/help - Show available commands"
            )
        )

    if command == "/courses":
        courses = await list_courses(client)
        return Reply(text=f"Available courses:\n{format_courses_menu(courses)}")

    return Reply(
        text="Sorry, I did not recognize that command. Send /courses to see our courses or /help."
    )
