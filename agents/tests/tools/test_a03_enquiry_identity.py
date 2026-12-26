"""Tests for A03: consent/enquiry capture, Telegram linking, and voice DTMF identity."""

import asyncio
from pathlib import Path
from uuid import UUID

import pytest

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.settings import AgentSettings
from shared.tools.leads import ConsentRequiredError, create_enquiry, request_assistance
from shared.tools.learner import UnverifiedCallerError, get_balance
from telegram_bot.adapter import TelegramAdapter, handle_telegram_event
from voice.identity import VoiceIdentityFlow

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts" / "examples"
COURSE_ID = UUID("7b3a74e6-a470-58e5-8806-74a72b487a07")


def _make_mock_settings() -> AgentSettings:
    return AgentSettings(
        api_base_url="http://mock.local/api/v1",
        api_mode="mock",
        agent_service_key="test-agent-service-key",
        contracts_dir=CONTRACTS_DIR,
    )


def test_enquiry_requires_consent_and_is_idempotent_per_intent() -> None:
    ctx = RequestContext(
        channel="voice",
        conversation_id="room-1",
        intent_id="call-lead-1",
    )

    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            with pytest.raises(ConsentRequiredError):
                await create_enquiry(
                    client,
                    ctx,
                    name="Asha",
                    phone="+919876543210",
                    course_id=COURSE_ID,
                    consent_given=False,
                )

            first = await create_enquiry(
                client,
                ctx,
                name="Asha",
                phone="+919876543210",
                course_id=COURSE_ID,
                consent_given=True,
                notes="morning",
            )
            # Retrying the same intent creates only one lead.
            second = await create_enquiry(
                client,
                ctx,
                name="Asha",
                phone="+919876543210",
                course_id=COURSE_ID,
                consent_given=True,
                notes="morning",
            )
            assert first.id == second.id
            assert first.stage == "new"

            assist = await request_assistance(
                client,
                ctx,
                contact="+919876543210",
                reason="Need evening batch details",
                consent_given=True,
            )
            assert assist.status == "queued"

    asyncio.run(run())


def test_telegram_link_balance_and_unlink() -> None:
    adapter = TelegramAdapter()

    def make_event(update_id: int, text: str):
        ev = adapter.normalize(
            {
                "update_id": update_id,
                "message": {
                    "chat": {"id": 777, "type": "private"},
                    "from": {"id": 777},
                    "text": text,
                },
            }
        )
        assert ev is not None
        return ev

    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            # Unlinked user cannot read balance.
            denied = await handle_telegram_event(make_event(1, "/balance"), client)
            assert "not linked" in denied.text.lower()

            # Bad code is rejected.
            bad_link = await handle_telegram_event(make_event(2, "/link 000000"), client)
            assert "could not link" in bad_link.text.lower()

            # Valid code links account and unlocks /balance.
            ok_link = await handle_telegram_event(make_event(3, "/link 123456"), client)
            assert "linked" in ok_link.text.lower()

            balance = await handle_telegram_event(
                make_event(4, "/balance"), client
            )
            assert "Due: ₹2,500" in balance.text
            assert len(balance.choices) > 0

            # Deep-link /start <code> auto-links without typing /link.
            deep = await handle_telegram_event(make_event(40, "/start 123456"), client)
            assert "linked" in deep.text.lower()
            assert ("Fee Balance", "menu:balance") in deep.choices

            # Reopening an expired link while linked shows the menu, not an error.
            again = await handle_telegram_event(make_event(41, "/start 000000"), client)
            assert "welcome back" in again.text.lower()

            # Unlink revokes session access.
            unlinked = await handle_telegram_event(make_event(5, "/unlink"), client)
            assert "unlinked" in unlinked.text.lower()

            denied_again = await handle_telegram_event(make_event(6, "/balance"), client)
            assert "not linked" in denied_again.text.lower()

    asyncio.run(run())


def test_voice_dtmf_identity_gates_balance_and_clears_on_hangup() -> None:
    flow = VoiceIdentityFlow(room_id="room-dtmf-1")

    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            # Unverified caller cannot read a balance.
            with pytest.raises(UnverifiedCallerError):
                await get_balance(client, flow.to_context(intent_id="bal-1"))

            # Even if caller gives a phone number, without valid DTMF verification it stays denied.
            flow.set_phone("+919876543210")
            assert await flow.verify(client, code="000000") is False
            with pytest.raises(UnverifiedCallerError):
                await get_balance(client, flow.to_context(intent_id="bal-2"))

            # Collect 6 DTMF digits: 6-5-4-3-2-1.
            code = None
            for digit in "654321":
                code = flow.push_dtmf_digit(digit)
            assert code == "654321"
            assert await flow.verify(client, code=code) is True

            summary = await get_balance(client, flow.to_context(intent_id="bal-3"))
            assert summary.due_paise == 250000

            # Hangup clears verification immediately.
            flow.state.clear()
            with pytest.raises(UnverifiedCallerError):
                await get_balance(client, flow.to_context(intent_id="bal-4"))

            # Direct client call with missing/invalid token also fails with 401.
            with pytest.raises(ApiClientError) as exc_info:
                await client.get_balance(bearer_token="bogus")
            assert exc_info.value.status_code == 401

    asyncio.run(run())
