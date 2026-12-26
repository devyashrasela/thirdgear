"""Tests for shared catalogue tools, Telegram /courses, and voice phone greeting."""

import asyncio
from pathlib import Path
from uuid import UUID

import pytest

from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.settings import AgentSettings
from shared.tools.catalogue import course_details, format_inr, list_courses
from telegram_bot.adapter import TelegramAdapter, handle_telegram_event
from voice.session import build_phone_greeting

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts" / "examples"


def _make_mock_settings() -> AgentSettings:
    return AgentSettings(
        api_base_url="http://mock.local/api/v1",
        api_mode="mock",
        contracts_dir=CONTRACTS_DIR,
    )


def test_catalogue_tools_and_course_details() -> None:
    assert format_inr(350000) == "₹3,500"
    assert format_inr(70050) == "₹700.50"

    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            courses = await list_courses(client)
            assert courses.total == 4

            car = await course_details(
                client, UUID("7b3a74e6-a470-58e5-8806-74a72b487a07")
            )
            assert car.name == "Car Learner"
            assert car.fee_paise == 750000

            with pytest.raises(ApiClientError) as exc_info:
                await course_details(
                    client, UUID("00000000-0000-0000-0000-000000000000")
                )
            assert exc_info.value.status_code == 404
            assert exc_info.value.code == "NOT_FOUND"

    asyncio.run(run())


def test_telegram_courses_and_voice_greeting_present_same_fees() -> None:
    adapter = TelegramAdapter()
    update = {
        "update_id": 101,
        "message": {
            "chat": {"id": 555, "type": "private"},
            "from": {"id": 555},
            "text": "/courses",
        },
    }
    event = adapter.normalize(update)
    assert event is not None
    # Duplicate update_id is ignored.
    assert adapter.normalize(update) is None
    # Group chat update is ignored.
    assert (
        adapter.normalize(
            {
                "update_id": 102,
                "message": {
                    "chat": {"id": -999, "type": "group"},
                    "from": {"id": 555},
                    "text": "/courses",
                },
            }
        )
        is None
    )

    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            tg_reply = await handle_telegram_event(event, client)
            voice_greeting = await build_phone_greeting(client)

        for expected_fee in ("₹3,500", "₹7,500", "₹10,500", "₹700"):
            assert expected_fee in tg_reply.text
            assert expected_fee in voice_greeting

    asyncio.run(run())
