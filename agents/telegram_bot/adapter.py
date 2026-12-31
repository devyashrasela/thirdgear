"""Telegram Bot API adapter and dispatch of commands, buttons and free text."""

import asyncio
import re
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from pydantic import ValidationError

from shared.channels.events import DeliveryReceipt, IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.schemas import AgentSessionRequest
from shared.tools.catalogue import format_courses_menu, list_courses, school_info
from shared.tools.leads import InvalidPhoneError, normalize_phone
from shared.workflows.confirmation import ConfirmationError
from shared.workflows.graph import ConversationWorkflow, WorkflowError
from shared.workflows.intent import IntentRouter
from shared.workflows.telegram_graph import run_telegram_graph
from telegram_bot import enquiry_flow, lessons_flow, records_flow
from telegram_bot.sessions import TOKEN_PREFIX, BotSessions
from telegram_bot.turn import (
    GUEST_MENU_CHOICES,
    LEARNER_MENU_CHOICES,
    Turn,
    not_linked,
)

_PHONE_PATTERN = re.compile(r"\+?\d[\d\s-]{8,14}\d")
_PRIVATE_COMMANDS = (
    "/lessons",
    "/book",
    "/move",
    "/cancel",
    "/balance",
    "/progress",
    "/licence",
    "/documents",
)
# Backend refusals whose message is meant for the person asking.
_SHOWABLE_STATUSES = (403, 404, 409, 422, 429)
_HELP_TEXT = (
    "/courses - courses and fees\n"
    "/enquire - join or ask for a trial lesson\n"
    "/lessons - your upcoming lessons\n"
    "/book - book a lesson\n"
    "/move - move a lesson\n"
    "/cancel - cancel a lesson\n"
    "/progress - lessons done and practice test\n"
    "/balance - bills and dues\n"
    "/licence - licence status and dates\n"
    "/documents - documents still needed\n"
    "/human - ask the office to call you\n"
    "/unlink - disconnect this Telegram account"
)

SendCallable = Callable[[str, str, list[tuple[str, str]]], Awaitable[bool]]


class RecipientBlockedError(Exception):
    """Raised by the send function when Telegram answers 403 for a chat."""


class TelegramAdapter:
    """Normalize private Telegram updates, deduplicate update IDs, and serialize turns."""

    def __init__(self, *, send_fn: SendCallable | None = None) -> None:
        self._send_fn = send_fn
        self._seen_update_ids: set[int] = set()
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        # Chats where sending was refused because the user blocked the bot.
        self.blocked: set[str] = set()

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
            self.blocked.discard(str(chat["id"]))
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
        try:
            delivered = await self._send_fn(recipient, reply.text, reply.choices)
        except RecipientBlockedError:
            self.blocked.add(recipient)
            return DeliveryReceipt(event_id="telegram", delivered=False, blocked=True)
        return DeliveryReceipt(event_id="telegram", delivered=delivered)

    async def acknowledge(self, event: IncomingEvent) -> None:
        """Mark a normalized Telegram update as acknowledged."""
        return None


async def _link_with_code(turn: Turn, code: str) -> Reply:
    try:
        await turn.client.link_telegram(
            AgentSessionRequest(external=turn.event.external_user_id, code=code)
        )
    except ApiClientError as exc:
        return Reply(
            text=f"Could not link your account: {exc.message}",
            choices=GUEST_MENU_CHOICES,
        )
    # A new identity must not inherit anything proposed before.
    turn.workflow.reset_conversation(turn.event.conversation_id)
    turn.sessions.reset(turn.event.conversation_id)
    return Reply(
        text="Your Telegram account is now linked! Choose an option below:",
        choices=LEARNER_MENU_CHOICES,
    )


async def _unlink(turn: Turn) -> Reply:
    context = await turn.context()
    if context is None or context.bearer_token is None:
        return Reply(
            text="Your Telegram account is not currently linked.",
            choices=GUEST_MENU_CHOICES,
        )
    await turn.client.unlink_channel("telegram", bearer_token=context.bearer_token)
    turn.workflow.reset_conversation(turn.event.conversation_id)
    turn.sessions.reset(turn.event.conversation_id)
    return Reply(text="Your Telegram account has been unlinked.", choices=GUEST_MENU_CHOICES)


async def _confirm(turn: Turn, token: str) -> Reply:
    context = await turn.context()
    if context is None:
        return not_linked()
    try:
        result = await turn.workflow.confirm_and_execute(turn.client, context, token=token)
    except ConfirmationError as exc:
        return Reply(text=str(exc), choices=LEARNER_MENU_CHOICES)
    except (ApiClientError, httpx.HTTPError, ValidationError) as exc:
        if isinstance(exc, ApiClientError) and exc.status_code < 500:
            turn.workflow.discard_pending(turn.event.conversation_id)
            return Reply(text=exc.message, choices=LEARNER_MENU_CHOICES)
        # The pending action keeps its key, so pressing again cannot write twice.
        return Reply(
            text=(
                "I could not confirm that yet. Press the button to try again, "
                "or check My Lessons."
            ),
            choices=[("Try again", token), ("My Lessons", "menu:lessons")],
        )
    return Reply(text=result.text, choices=LEARNER_MENU_CHOICES)


async def _start(turn: Turn) -> Reply:
    if await turn.context() is not None:
        return Reply(
            text="Welcome back to ThirdGear Driving School. What would you like to check?",
            choices=LEARNER_MENU_CHOICES,
        )
    return Reply(
        text=(
            "Welcome to ThirdGear Driving School.\n"
            "Tap a button below. To link your learner account, sign in to the web portal, "
            "choose 'Connect Telegram'."
        ),
        choices=GUEST_MENU_CHOICES,
    )


async def _command(turn: Turn, command: str, parts: list[str]) -> Reply:
    if command == "/start" and len(parts) >= 2:
        reply = await _link_with_code(turn, parts[1])
        # An old or reused link must not show an error to someone already linked.
        linked = reply.choices == LEARNER_MENU_CHOICES
        if linked or await turn.context() is None:
            return reply
    if command == "/start":
        return await _start(turn)
    if command == "/help":
        reply = await _start(turn)
        return Reply(text=_HELP_TEXT, choices=reply.choices)
    if command == "/link":
        if len(parts) < 2:
            return Reply(
                text="Choose 'Connect Telegram' in the web portal.",
                choices=GUEST_MENU_CHOICES,
            )
        return await _link_with_code(turn, parts[1])
    if command == "/unlink":
        return await _unlink(turn)
    if command == "/human":
        return await enquiry_flow.start_callback(turn)
    if command == "/enquire":
        return await enquiry_flow.start_enquiry(turn)

    if command in ("/courses", "/school"):
        if command == "/courses":
            courses = await list_courses(turn.client)
            text = f"Available courses:\n{format_courses_menu(courses)}"
        else:
            school = await school_info(turn.client)
            text = "\n".join(
                x for x in (school.name, school.address or school.city, school.hours) if x
            )
        linked = await turn.context() is not None
        return Reply(text=text, choices=LEARNER_MENU_CHOICES if linked else GUEST_MENU_CHOICES)

    if command in _PRIVATE_COMMANDS:
        context = await turn.context()
        if context is None:
            return not_linked()
        if command == "/lessons":
            return await lessons_flow.show_lessons(turn, context)
        if command == "/book":
            return await lessons_flow.start_booking(turn, context)
        if command in ("/move", "/cancel"):
            return await lessons_flow.choose_lesson(turn, context, command.removeprefix("/"))
        return await records_flow.answer(turn, context, command)

    linked = await turn.context() is not None
    return Reply(
        text="Choose an option below or send /help to see what I can do:",
        choices=LEARNER_MENU_CHOICES if linked else GUEST_MENU_CHOICES,
    )


async def _button(turn: Turn, token: str) -> Reply:
    if token.startswith("menu:"):
        turn.chat.flow = None
        turn.workflow.discard_pending(turn.event.conversation_id)
        return await _command(turn, f"/{token.removeprefix('menu:')}", [])
    if token.startswith("confirm:"):
        return await _confirm(turn, token)

    choice = None
    if token.startswith(TOKEN_PREFIX):
        choice = turn.sessions.resolve(
            turn.event.conversation_id, turn.event.external_user_id, token
        )
    if choice is None:
        return Reply(
            text="That button has expired. Send /start to see the menu again.",
            choices=GUEST_MENU_CHOICES,
        )
    if choice.action == "abort":
        turn.workflow.discard_pending(turn.event.conversation_id)
        turn.sessions.reset(turn.event.conversation_id)
        reply = await _start(turn)
        return Reply(text="Okay, nothing was changed.", choices=reply.choices)
    if choice.action == "enquiry":
        return await enquiry_flow.on_option(turn, choice.data)
    if choice.action == "callback":
        return await enquiry_flow.send_callback(turn, choice.data["phone"])

    context = await turn.context()
    if context is None:
        return not_linked()
    return await lessons_flow.handle_choice(turn, context, choice.action, choice.data)


async def _text(turn: Turn, text: str, router: IntentRouter | None) -> Reply:
    parts = text.split()
    if parts and parts[0].startswith("/"):
        turn.chat.flow = None
        turn.workflow.discard_pending(turn.event.conversation_id)
        # Commands may arrive as /book@BotName.
        return await _command(turn, parts[0].lower().split("@")[0], parts)
    flow = turn.chat.flow
    if flow is not None and flow["step"] == "callback" and not any(c.isdigit() for c in text):
        turn.chat.flow = None  # They asked something else instead of sending a number.
    if turn.chat.flow is not None:
        return await enquiry_flow.on_text(turn, text)
    if _PHONE_PATTERN.fullmatch(text):
        try:
            return enquiry_flow.offer_callback(turn, normalize_phone(text))
        except InvalidPhoneError:
            pass

    turn.chat.remember("user", text)
    linked = await turn.context() is not None
    result = await run_telegram_graph(
        text=text,
        client=turn.client,
        router=router,
        history=turn.chat.history,
        linked=linked,
    )
    if result.get("route") == "unlink_guard":
        # Free text never disconnects an account by itself.
        reply = Reply(
            text=result.get("reply_text") or "Do you want to disconnect this Telegram account?",
            choices=[("Unlink", "menu:unlink"), turn.button("No", "abort")],
        )
        turn.chat.remember("assistant", reply.text)
        return reply
    command = result.get("command")
    if command:
        reply = await _command(turn, command, [])
        turn.chat.remember("assistant", reply.text)
        return reply
    reply_text = result.get("reply_text") or "Choose an option below or send /help:"
    reply = Reply(
        text=reply_text,
        choices=LEARNER_MENU_CHOICES if linked else GUEST_MENU_CHOICES,
    )
    turn.chat.remember("assistant", reply.text)
    return reply


async def handle_telegram_event(
    event: IncomingEvent,
    client: ThirdGearClient,
    *,
    workflow: ConversationWorkflow | None = None,
    sessions: BotSessions | None = None,
    router: IntentRouter | None = None,
) -> Reply:
    """Answer one private update.

    Pass the same workflow and sessions on every call; multi-step flows live in them.
    """
    turn = Turn(event, client, workflow or ConversationWorkflow(), sessions or BotSessions())
    try:
        if event.action_token:
            return await _button(turn, event.action_token)
        return await _text(turn, event.text, router)
    except WorkflowError as exc:
        return Reply(text=str(exc), choices=LEARNER_MENU_CHOICES)
    except ApiClientError as exc:
        if exc.status_code not in _SHOWABLE_STATUSES:
            raise
        return Reply(text=exc.message, choices=LEARNER_MENU_CHOICES)
