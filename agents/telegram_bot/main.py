"""Telegram long-polling worker entrypoint."""

import asyncio
import json
import logging

import httpx

from shared.client.api import ThirdGearClient
from shared.settings import AgentSettings
from telegram_bot.adapter import TelegramAdapter, handle_telegram_event

logger = logging.getLogger(__name__)


async def run_polling(settings: AgentSettings | None = None) -> None:
    """Poll Telegram Bot API for private updates and route commands to shared tools."""
    cfg = settings or AgentSettings()
    token = cfg.telegram_bot_token.get_secret_value()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is required to run Telegram polling.")

    base_url = f"https://api.telegram.org/bot{token}"
    offset = 0

    async with (
        ThirdGearClient(cfg) as api_client,
        httpx.AsyncClient(timeout=35.0) as tg_http,
    ):
        async def _send(chat_id: str, text: str, choices: list[tuple[str, str]]) -> bool:
            payload: dict[str, object] = {"chat_id": chat_id, "text": text}
            if choices:
                payload["reply_markup"] = {
                    "inline_keyboard": [
                        [{"text": label, "callback_data": data}] for label, data in choices
                    ]
                }
            resp = await tg_http.post(f"{base_url}/sendMessage", json=payload)
            return resp.is_success

        adapter = TelegramAdapter(send_fn=_send)
        logger.info("Starting Telegram polling worker (api_mode=%s).", cfg.api_mode)

        while True:
            resp = await tg_http.get(
                f"{base_url}/getUpdates",
                params={
                    "timeout": 30,
                    "offset": offset,
                    "allowed_updates": json.dumps(["message", "callback_query"]),
                },
            )
            if not resp.is_success:
                logger.warning("Telegram getUpdates returned status=%d", resp.status_code)
                await asyncio.sleep(2.0)
                continue
            data = resp.json()
            for update in data.get("result", []):
                offset = max(offset, update["update_id"] + 1)
                event = adapter.normalize(update)
                if event is None:
                    continue
                reply = await handle_telegram_event(event, api_client)
                await adapter.send(event.conversation_id, reply)
                await adapter.acknowledge(event)


def main() -> None:
    """CLI entrypoint for `python -m telegram_bot.main`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run_polling())


if __name__ == "__main__":
    main()
