"""Telegram Bot API adapter, per-conversation serialization, and button-driven UX."""

import asyncio
import re
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any

from shared.channels.context import RequestContext
from shared.channels.events import DeliveryReceipt, IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.schemas import AgentSessionRequest, AssistanceRequest, LicenceStatus
from shared.tools.catalogue import format_courses_menu, format_inr, list_courses
from shared.tools.learner import get_balance, licence_status, progress
from shared.tools.lessons import format_ist, my_lessons
from shared.workflows.confirmation import ConfirmationError
from shared.workflows.graph import ConversationWorkflow

_PHONE_PATTERN = re.compile(r"\+?\d[\d\s-]{8,14}\d")

SendCallable = Callable[[str, str, list[tuple[str, str]]], Awaitable[bool]]

_GUEST_MENU_CHOICES: list[tuple[str, str]] = [
    ("View Courses", "menu:courses"),
    ("Request Callback", "menu:human"),
]

_LEARNER_MENU_CHOICES: list[tuple[str, str]] = [
    ("My Lessons", "menu:lessons"),
    ("Fee Balance", "menu:balance"),
    ("Progress", "menu:progress"),
    ("Licence Status", "menu:licence"),
    ("View Courses", "menu:courses"),
    ("Unlink Account", "menu:unlink"),
]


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
    except ApiClientError as exc:
        # Only "not linked" and "not allowed" mean a guest; anything else is a fault.
        if exc.code == "LINK_REQUIRED" or exc.status_code == 403:
            return None
        raise
    return RequestContext(
        channel="telegram",
        conversation_id=event.conversation_id,
        intent_id=f"tg-{event.event_id}",
        bearer_token=session.access_token,
        actor_id=session.actor_id,
    )


def _licence_text(status: LicenceStatus) -> str:
    if not status.items:
        return "No licence record yet. Please ask reception."
    case = status.items[0].data
    lines = [f"Licence stage: {case.stage.replace('_', ' ')}"]
    for label, value in (
        ("Issued", case.issued_on),
        ("Test eligible from", case.eligible_on),
        ("Expires", case.expires_on),
    ):
        if value:
            lines.append(f"• {label}: {date.fromisoformat(value):%d %b %Y}")
    return "\n".join(lines)


async def _link_with_code(
    event: IncomingEvent, client: ThirdGearClient, code: str
) -> Reply:
    try:
        await client.link_telegram(
            AgentSessionRequest(external=event.external_user_id, code=code)
        )
    except ApiClientError as exc:
        return Reply(
            text=f"Could not link your account: {exc.message}",
            choices=_GUEST_MENU_CHOICES,
        )
    return Reply(
        text="Your Telegram account is now linked! Choose an option below:",
        choices=_LEARNER_MENU_CHOICES,
    )


async def handle_telegram_event(
    event: IncomingEvent,
    client: ThirdGearClient,
    *,
    workflow: ConversationWorkflow | None = None,
) -> Reply:
    """Handle Telegram deep links, button callbacks, and commands."""
    command = ""
    parts: list[str] = []

    if event.action_token:
        if event.action_token.startswith("menu:"):
            command = f"/{event.action_token.removeprefix('menu:')}"
        elif workflow is not None:
            ctx = await _verified_context(event, client)
            if ctx is None:
                return Reply(
                    text="Please choose 'Connect Telegram' in the web portal first.",
                    choices=_GUEST_MENU_CHOICES,
                )
            try:
                res = await workflow.confirm_and_execute(
                    client, ctx, token=event.action_token
                )
                return Reply(text=res.text, choices=_LEARNER_MENU_CHOICES)
            except ConfirmationError as exc:
                return Reply(text=str(exc), choices=_LEARNER_MENU_CHOICES)
    else:
        parts = event.text.split()
        command = parts[0].lower() if parts else ""

    if not event.action_token and _PHONE_PATTERN.fullmatch(event.text):
        await client.request_assistance(
            AssistanceRequest(contact=event.text, reason="Callback requested on Telegram"),
            idempotency_key=f"tg-{event.event_id}",
        )
        return Reply(
            text="Thank you. Our office will call you back on that number.",
            choices=_GUEST_MENU_CHOICES,
        )

    if command == "/start" and len(parts) >= 2:
        reply = await _link_with_code(event, client, parts[1])
        # An old or reused link must not show an error to someone already linked.
        linked = reply.choices == _LEARNER_MENU_CHOICES
        if linked or await _verified_context(event, client) is None:
            return reply

    if command in ("/start", "/help"):
        ctx = await _verified_context(event, client)
        if ctx is not None:
            return Reply(
                text="Welcome back to ThirdGear Driving School. What would you like to check?",
                choices=_LEARNER_MENU_CHOICES,
            )
        return Reply(
            text=(
                "Welcome to ThirdGear Driving School.\n"
                "Tap a button below. To link your learner account, sign in to the web portal, "
                "choose 'Connect Telegram'."
            ),
            choices=_GUEST_MENU_CHOICES,
        )

    if command == "/courses":
        courses = await list_courses(client)
        ctx = await _verified_context(event, client)
        return Reply(
            text=f"Available courses:\n{format_courses_menu(courses)}",
            choices=_LEARNER_MENU_CHOICES if ctx else _GUEST_MENU_CHOICES,
        )

    if command == "/link":
        if len(parts) < 2:
            return Reply(
                text="Choose 'Connect Telegram' in the web portal.",
                choices=_GUEST_MENU_CHOICES,
            )
        return await _link_with_code(event, client, parts[1])

    if command == "/unlink":
        ctx = await _verified_context(event, client)
        if ctx is None or ctx.bearer_token is None:
            return Reply(
                text="Your Telegram account is not currently linked.",
                choices=_GUEST_MENU_CHOICES,
            )
        await client.unlink_channel("telegram", bearer_token=ctx.bearer_token)
        if workflow is not None:
            workflow.reset_conversation(event.conversation_id)
        return Reply(
            text="Your Telegram account has been unlinked.",
            choices=_GUEST_MENU_CHOICES,
        )

    if command == "/human":
        return Reply(
            text="Reply with your phone number if you agree to our office calling you back.",
            choices=_GUEST_MENU_CHOICES,
        )

    if command in ("/balance", "/lessons", "/progress", "/licence"):
        ctx = await _verified_context(event, client)
        if ctx is None:
            return Reply(
                text=(
                    "Your account is not linked yet. Choose 'Connect Telegram' in the web portal."
                ),
                choices=_GUEST_MENU_CHOICES,
            )

        if command == "/balance":
            summary = await get_balance(client, ctx)
            return Reply(
                text=(
                    f"Fee summary:\n"
                    f"• Total: {format_inr(summary.charged_paise)}\n"
                    f"• Paid: {format_inr(summary.paid_paise)}\n"
                    f"• Due: {format_inr(summary.due_paise)}"
                ),
                choices=_LEARNER_MENU_CHOICES,
            )

        if command == "/lessons":
            bookings = await my_lessons(client, ctx)
            upcoming = sorted(
                (
                    b
                    for b in bookings.items
                    if b.status in ("scheduled", "in_progress", "needs_reassignment")
                    and b.ends_at > datetime.now(UTC)
                ),
                key=lambda b: b.starts_at,
            )
            if not upcoming:
                return Reply(text="You have no upcoming lessons.", choices=_LEARNER_MENU_CHOICES)
            lines = [
                f"• {format_ist(b.starts_at)} ({b.status.replace('_', ' ')})" for b in upcoming[:10]
            ]
            return Reply(
                text="Your lessons:\n" + "\n".join(lines),
                choices=_LEARNER_MENU_CHOICES,
            )

        if command == "/progress":
            prog = await progress(client, ctx)
            note = f"\nInstructor note: {prog.latest_note}" if prog.latest_note else ""
            return Reply(
                text=f"Progress: {prog.completed_lessons}/{prog.total_lessons} lessons.{note}",
                choices=_LEARNER_MENU_CHOICES,
            )

        if command == "/licence":
            return Reply(
                text=_licence_text(await licence_status(client, ctx)),
                choices=_LEARNER_MENU_CHOICES,
            )

    return Reply(
        text="Choose an option below or send /courses to browse our courses:",
        choices=_GUEST_MENU_CHOICES,
    )
