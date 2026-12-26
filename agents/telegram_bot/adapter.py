"""Telegram Bot API adapter, per-conversation serialization, and deterministic commands."""

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from shared.channels.context import RequestContext
from shared.channels.events import DeliveryReceipt, IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.schemas import AgentSessionRequest
from shared.tools.catalogue import format_courses_menu, format_inr, list_courses
from shared.tools.learner import get_balance, licence_status, progress
from shared.tools.lessons import my_lessons
from shared.workflows.confirmation import ConfirmationError
from shared.workflows.graph import ConversationWorkflow

SendCallable = Callable[[str, str, list[tuple[str, str]]], Awaitable[bool]]


class TelegramAdapter:
    """Normalize private Telegram updates, deduplicate update IDs, and serialize turns."""

    def __init__(self, *, send_fn: SendCallable | None = None) -> None:
        self._send_fn = send_fn
        self._seen_update_ids: set[int] = set()
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def conversation_lock(self, conversation_id: str) -> asyncio.Lock:
        """Return per-conversation lock to serialize turns."""
        return self._locks[conversation_id]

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


async def _verified_context(
    event: IncomingEvent, client: ThirdGearClient
) -> RequestContext | None:
    try:
        session = await client.exchange_agent_session(
            AgentSessionRequest(external=event.external_user_id)
        )
    except ApiClientError:
        return None
    return RequestContext(
        channel="telegram",
        conversation_id=event.conversation_id,
        intent_id=f"tg-{event.event_id}",
        bearer_token=session.access_token,
        actor_id=session.actor_id,
    )


async def handle_telegram_event(
    event: IncomingEvent,
    client: ThirdGearClient,
    *,
    workflow: ConversationWorkflow | None = None,
    default_enrollment_id: UUID | None = None,
) -> Reply:
    """Handle deterministic Telegram commands and callback confirmations."""
    if event.action_token and workflow is not None:
        ctx = await _verified_context(event, client)
        if ctx is None:
            return Reply(text="Please link your account with /link <code> first.")
        try:
            res = await workflow.confirm_and_execute(client, ctx, token=event.action_token)
            return Reply(text=res.text)
        except ConfirmationError as exc:
            return Reply(text=str(exc))

    parts = event.text.split()
    command = parts[0].lower() if parts else ""

    if command in ("/start", "/help"):
        return Reply(
            text=(
                "Welcome to ThirdGear Driving School.\n"
                "Commands:\n"
                "/courses - View available courses and fees\n"
                "/link <code> - Link your learner account\n"
                "/lessons - View your scheduled lessons\n"
                "/balance - Check your fee balance\n"
                "/progress - Check lesson progress\n"
                "/licence - Check LLR/DL status\n"
                "/human - Request office assistance\n"
                "/unlink - Unlink your Telegram account"
            )
        )

    if command == "/courses":
        courses = await list_courses(client)
        return Reply(text=f"Available courses:\n{format_courses_menu(courses)}")

    if command == "/link":
        if len(parts) < 2:
            return Reply(text="Please send /link <your-6-digit-code> to link your account.")
        try:
            await client.link_telegram(
                AgentSessionRequest(external=event.external_user_id, code=parts[1])
            )
        except ApiClientError as exc:
            return Reply(text=f"Could not link account: {exc.message}")
        return Reply(text="Your Telegram account is now linked.")

    if command == "/unlink":
        ctx = await _verified_context(event, client)
        if ctx is None or ctx.bearer_token is None:
            return Reply(text="Your Telegram account is not currently linked.")
        await client.unlink_channel("telegram", bearer_token=ctx.bearer_token)
        if workflow is not None:
            workflow.reset_conversation(event.conversation_id)
        return Reply(text="Your Telegram account has been unlinked.")

    if command == "/human":
        return Reply(
            text="Please share your phone number and consent so our office team can call you back."
        )

    if command in ("/balance", "/lessons", "/progress", "/licence"):
        ctx = await _verified_context(event, client)
        if ctx is None:
            return Reply(
                text="Your account is not linked. Please link it first with /link <code>."
            )

        if command == "/balance":
            enrollment_id = default_enrollment_id or UUID(
                "20dc240a-ab59-47b7-87ef-c1a61507a811"
            )
            summary = await get_balance(client, ctx, enrollment_id=enrollment_id)
            return Reply(
                text=(
                    f"Fee summary: Total {format_inr(summary.total_paise)}, "
                    f"Paid {format_inr(summary.paid_paise)}, "
                    f"Due {format_inr(summary.due_paise)}."
                )
            )

        if command == "/lessons":
            bookings = await my_lessons(client, ctx)
            if not bookings.items:
                return Reply(text="You have no upcoming lessons.")
            lines = [
                f"- {b.status} (v{b.version}): {b.starts_at.isoformat()} to {b.ends_at.isoformat()}"
                for b in bookings.items
            ]
            return Reply(text="Your lessons:\n" + "\n".join(lines))

        if command == "/progress":
            prog = await progress(client, ctx)
            note = f" Note: {prog.latest_note}" if prog.latest_note else ""
            return Reply(
                text=f"Progress: {prog.completed_lessons}/{prog.total_lessons} lessons.{note}"
            )

        if command == "/licence":
            lic = await licence_status(client, ctx)
            return Reply(text=f"Licence stage: {lic.stage} (LLR: {lic.llr_number or 'pending'}).")

    return Reply(
        text="Sorry, I did not recognize that command. Send /courses to see our courses or /help."
    )
