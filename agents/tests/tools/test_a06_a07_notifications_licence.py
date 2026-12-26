"""Tests for A06-A07: notifications, progress, licence, documents, and Telegram commands."""

import asyncio
from pathlib import Path

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import AgentLinkRequest, AgentSessionRequest
from shared.settings import AgentSettings
from shared.tools.catalogue import school_info
from shared.tools.learner import (
    licence_status,
    my_courses,
    my_profile,
    pending_documents,
    progress,
)
from telegram_bot.adapter import TelegramAdapter, handle_telegram_event
from telegram_bot.notifications import NotificationDeliveryWorker

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts" / "examples"


def _make_settings() -> AgentSettings:
    return AgentSettings(
        api_base_url="http://mock.local/api/v1",
        api_mode="mock",
        agent_service_key="test-agent-key",
        contracts_dir=CONTRACTS_DIR,
    )


def test_notification_delivery_and_dedupe() -> None:
    sent: list[tuple[str, str]] = []

    async def fake_send(chat_id: str, text: str, choices) -> bool:
        sent.append((chat_id, text))
        return True

    adapter = TelegramAdapter(send_fn=fake_send)

    async def run() -> None:
        async with ThirdGearClient(_make_settings()) as client:
            worker = NotificationDeliveryWorker(client, adapter)
            count = await worker.process_once()
            assert count == 1
            assert len(sent) == 1
            assert "07:00 IST" in sent[0][1]

            # Second poll finds nothing left to deliver.
            assert await worker.process_once() == 0

    asyncio.run(run())


def test_progress_licence_documents_and_telegram_commands() -> None:
    adapter = TelegramAdapter()

    async def run() -> None:
        async with ThirdGearClient(_make_settings()) as client:
            school = await school_info(client)
            assert school.timezone == "Asia/Kolkata"

            await client.link_telegram(
                AgentLinkRequest(external_user_id="777", code="123456")
            )
            session = await client.exchange_agent_session(
                AgentSessionRequest(channel="telegram", external_user_id="777")
            )
            ctx = RequestContext(
                channel="telegram",
                conversation_id="777",
                intent_id="info-1",
                bearer_token=session.access_token,
                actor_id=session.actor_id,
            )

            prof = await my_profile(client, ctx)
            assert prof.name == "Asha Learner"
            enrolls = await my_courses(client, ctx)
            assert enrolls.items[0].remaining_unreserved == 7
            prog = await progress(client, ctx)
            assert prog.completed_lessons == 8
            lic = await licence_status(client, ctx)
            assert lic.stage == "llr_active"
            docs = await pending_documents(client, ctx)
            assert any(d.status == "pending" for d in docs.items)

            ev_lessons = adapter.normalize(
                {
                    "update_id": 501,
                    "message": {
                        "chat": {"id": 777, "type": "private"},
                        "from": {"id": 777},
                        "text": "/lessons",
                    },
                }
            )
            ev_prog = adapter.normalize(
                {
                    "update_id": 502,
                    "message": {
                        "chat": {"id": 777, "type": "private"},
                        "from": {"id": 777},
                        "text": "/progress",
                    },
                }
            )
            ev_lic = adapter.normalize(
                {
                    "update_id": 503,
                    "message": {
                        "chat": {"id": 777, "type": "private"},
                        "from": {"id": 777},
                        "text": "/licence",
                    },
                }
            )
            assert ev_lessons and ev_prog and ev_lic

            assert "scheduled" in (await handle_telegram_event(ev_lessons, client)).text
            assert "8/20" in (await handle_telegram_event(ev_prog, client)).text
            assert "llr_active" in (await handle_telegram_event(ev_lic, client)).text

    asyncio.run(run())
