"""A failing API call or malformed response must not stop the Telegram worker."""

import asyncio

import httpx
import pytest

from shared.client.api import ThirdGearClient
from shared.settings import AgentSettings
from telegram_bot.adapter import TelegramAdapter
from telegram_bot.main import process_event


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"items": [{"name": "broken"}]}),
        httpx.Response(500, text="boom"),
        httpx.ConnectError("backend down"),
    ],
)
def test_failed_turn_sends_apology(response: httpx.Response | Exception) -> None:
    sent: list[str] = []

    async def fake_send(chat_id: str, text: str, choices) -> bool:
        sent.append(text)
        return True

    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    async def run() -> None:
        adapter = TelegramAdapter(send_fn=fake_send)
        event = adapter.normalize(
            {
                "update_id": 1,
                "message": {"chat": {"id": 7, "type": "private"}, "text": "/courses"},
            }
        )
        assert event is not None
        async with ThirdGearClient(
            AgentSettings(api_mode="http"), transport=httpx.MockTransport(handler)
        ) as client:
            await process_event(event, adapter, client)

    asyncio.run(run())
    assert len(sent) == 1
    assert "try again" in sent[0]
