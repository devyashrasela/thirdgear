"""A failing API call or malformed response must not stop the Telegram worker."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest

from shared.client.api import ThirdGearClient
from shared.settings import AgentSettings
from telegram_bot import main as polling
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


def test_polling_recovers_from_malformed_provider_data(monkeypatch) -> None:
    offsets = []
    delays = []
    received = []
    updates = iter([
        httpx.Response(200, content=b"{"),
        httpx.Response(200, json={"ok": True, "result": None}),
        httpx.Response(200, json={"ok": True, "result": [{}]}),
        httpx.Response(200, json={"ok": True, "result": [
            {"update_id": 5, "message": {"chat": "bad"}},
            {"update_id": 6, "message": {"chat": {"id": 7, "type": "private"}, "text": "/help"}},
        ]}),
    ])

    def handler(request):
        offsets.append(request.url.params["offset"])
        result = next(updates, None)
        if result is None:
            raise asyncio.CancelledError
        return result

    def transport_client(**_options):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def sleep(delay):
        delays.append(delay)

    async def no_delivery(_worker):
        return

    async def record(event, *_args, **_kwargs):
        received.append(event.text)

    monkeypatch.setattr(polling, "httpx", SimpleNamespace(AsyncClient=transport_client, HTTPError=httpx.HTTPError))
    monkeypatch.setattr(polling, "asyncio", SimpleNamespace(sleep=sleep, create_task=asyncio.create_task))
    monkeypatch.setattr(polling, "deliver_notifications", no_delivery)
    monkeypatch.setattr(polling, "process_event", record)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(polling.run_polling(AgentSettings(telegram_bot_token="fixture")))
    assert offsets == ["0", "0", "0", "0", "7"]
    assert delays == [2.0, 2.0, 2.0]
    assert received == ["/help"]
