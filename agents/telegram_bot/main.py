"""Telegram long-polling worker entrypoint."""

import asyncio
import json
import logging
import ssl

import httpx
import truststore
from pydantic import ValidationError

from shared.channels.events import IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.settings import AgentSettings
from shared.workflows.graph import ConversationWorkflow
from shared.workflows.intent import IntentRouter
from telegram_bot.adapter import (
    RecipientBlockedError,
    TelegramAdapter,
    handle_telegram_event,
)
from telegram_bot.notifications import NotificationDeliveryWorker
from telegram_bot.sessions import BotSessions

logger = logging.getLogger(__name__)


_NOTIFY_EVERY_SECONDS = 30.0
_FAILURE_TEXT = "Sorry, I couldn't get that just now. Please try again in a few minutes."


def build_inline_keyboard(
    choices: list[tuple[str, str]],
    *,
    columns: int = 2,
) -> list[list[dict[str, str]]]:
    """Arrange Telegram inline buttons into a compact multi-column grid."""
    step = max(1, columns)
    buttons = [{"text": label, "callback_data": data} for label, data in choices]
    return [buttons[i : i + step] for i in range(0, len(buttons), step)]


async def process_event(
    event: IncomingEvent,
    adapter: TelegramAdapter,
    api_client: ThirdGearClient,
    *,
    workflow: ConversationWorkflow | None = None,
    sessions: BotSessions | None = None,
    router: IntentRouter | None = None,
) -> None:
    """Answer one update. A failure here must never stop the polling loop."""
    try:
        try:
            reply = await handle_telegram_event(
                event, api_client, workflow=workflow, sessions=sessions, router=router
            )
        except ApiClientError as exc:
            logger.warning(
                "API error event_id=%s status=%d code=%s", event.event_id, exc.status_code, exc.code
            )
            reply = Reply(text=_FAILURE_TEXT)
        except ValidationError as exc:
            # Log field names only: the values may be personal data.
            fields = [".".join(map(str, error["loc"])) for error in exc.errors()]
            logger.error("Unexpected API response event_id=%s fields=%s", event.event_id, fields)
            reply = Reply(text=_FAILURE_TEXT)
        except Exception as exc:
            logger.error("Handling failed event_id=%s error=%s", event.event_id, type(exc).__name__)
            reply = Reply(text=_FAILURE_TEXT)

        receipt = await adapter.send(event.conversation_id, reply)
        logger.info("Sent reply event_id=%s delivered=%s", event.event_id, receipt.delivered)
        await adapter.acknowledge(event)
    except httpx.HTTPError as exc:
        # The exception message can contain the bot token, so log the type only.
        logger.warning("Reply not sent event_id=%s error=%s", event.event_id, type(exc).__name__)


async def deliver_notifications(worker: NotificationDeliveryWorker) -> None:
    """Send lesson notices and reminders. One failed round never stops the next."""
    while True:
        try:
            await worker.process_once()
        except Exception as exc:
            logger.warning("Notification delivery error=%s", type(exc).__name__)
        await asyncio.sleep(_NOTIFY_EVERY_SECONDS)


async def run_polling(settings: AgentSettings | None = None) -> None:
    """Poll Telegram Bot API for private updates and route commands to shared tools."""
    cfg = settings or AgentSettings()
    token = cfg.telegram_bot_token.get_secret_value()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required to run Telegram polling.")

    base_url = f"https://api.telegram.org/bot{token}"
    offset = 0

    ssl_ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    async with (
        ThirdGearClient(cfg) as api_client,
        httpx.AsyncClient(timeout=35.0, verify=ssl_ctx) as tg_http,
    ):
        async def _send(chat_id: str, text: str, choices: list[tuple[str, str]]) -> bool:
            payload: dict[str, object] = {"chat_id": chat_id, "text": text}
            if choices:
                payload["reply_markup"] = {
                    "inline_keyboard": build_inline_keyboard(choices, columns=2)
                }
            resp = await tg_http.post(f"{base_url}/sendMessage", json=payload)
            if resp.status_code == 403:
                raise RecipientBlockedError
            if not resp.is_success:
                logger.warning("Telegram sendMessage failed status=%d", resp.status_code)
            return resp.is_success

        adapter = TelegramAdapter(send_fn=_send)
        workflow = ConversationWorkflow()
        sessions = BotSessions()
        router = IntentRouter(cfg)
        logger.info(
            "Starting Telegram polling worker (api_mode=%s, free_text=%s).",
            cfg.api_mode,
            "groq" if router.uses_model else "keywords",
        )
        # Keep a reference so the task is not garbage collected.
        delivery = asyncio.create_task(
            deliver_notifications(NotificationDeliveryWorker(api_client, adapter))
        )
        logger.debug("Notification delivery task %s", delivery.get_name())

        while True:
            try:
                resp = await tg_http.get(
                    f"{base_url}/getUpdates",
                    params={
                        "timeout": 15,
                        "offset": offset,
                        "allowed_updates": json.dumps(["message", "callback_query"]),
                    },
                )
            except httpx.HTTPError as exc:
                logger.warning("Telegram getUpdates error=%s", type(exc).__name__)
                await asyncio.sleep(2.0)
                continue
            if not resp.is_success:
                logger.warning("Telegram getUpdates returned status=%d", resp.status_code)
                await asyncio.sleep(2.0)
                continue
            try:
                data = resp.json()
            except ValueError:
                data = None
            updates = data.get("result") if isinstance(data, dict) and data.get("ok") is True else None
            if not isinstance(updates, list):
                logger.warning("Telegram returned an invalid updates response")
                await asyncio.sleep(2.0)
                continue
            previous_offset = offset
            for update in updates:
                update_id = update.get("update_id") if isinstance(update, dict) else None
                if type(update_id) is not int or update_id < previous_offset:
                    continue
                offset = max(offset, update_id + 1)
                if isinstance(update.get("callback_query"), dict):
                    cb_id = update["callback_query"].get("id")
                    if isinstance(cb_id, str) and cb_id:
                        try:
                            await tg_http.post(
                                f"{base_url}/answerCallbackQuery",
                                json={"callback_query_id": cb_id},
                            )
                        except httpx.HTTPError as exc:
                            logger.warning("Button acknowledgement error=%s", type(exc).__name__)
                try:
                    event = adapter.normalize(update)
                except (AttributeError, KeyError, TypeError, ValidationError):
                    logger.warning("Telegram returned an invalid update")
                    continue
                if event is None:
                    continue
                logger.info("Handling Telegram event_id=%s", event.event_id)
                await process_event(
                    event,
                    adapter,
                    api_client,
                    workflow=workflow,
                    sessions=sessions,
                    router=router,
                )
            if updates and offset == previous_offset:
                await asyncio.sleep(2.0)


def main() -> None:
    """CLI entrypoint for `python -m telegram_bot.main`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # httpx logs full request URLs at INFO, and Telegram URLs contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run_polling())


if __name__ == "__main__":
    main()
