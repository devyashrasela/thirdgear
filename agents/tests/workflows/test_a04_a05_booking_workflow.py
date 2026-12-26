"""Tests for A04-A05: confirmation binding, stale-slot/version recovery, and session edges."""

import asyncio
from pathlib import Path
from uuid import UUID

import pytest

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.mock import FixtureMockTransport
from shared.client.schemas import AgentSessionRequest
from shared.providers.groq_pool import GroqAllCoolingDownError
from shared.settings import AgentSettings
from shared.workflows.confirmation import ConfirmationError
from shared.workflows.graph import ConversationWorkflow
from voice.session import VoiceSessionManager

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts" / "examples"
ENROLLMENT_ID = UUID("20dc240a-ab59-47b7-87ef-c1a61507a811")
BOOKING_ID = UUID("59ab839f-a7fd-4048-91b0-757ff2880972")


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_settings() -> AgentSettings:
    return AgentSettings(
        api_base_url="http://mock.local/api/v1",
        api_mode="mock",
        agent_service_key="test-agent-key",
        contracts_dir=CONTRACTS_DIR,
    )


def test_confirmation_binding_ttl_and_no_repeat_execution() -> None:
    clock = FakeClock()
    workflow = ConversationWorkflow(clock=clock)

    async def run() -> None:
        async with ThirdGearClient(_make_settings()) as client:
            session = await client.exchange_agent_session(
                AgentSessionRequest(
                    channel="voice",
                    phone="+919876543210",
                    code="654321",
                )
            )
            ctx = RequestContext(
                channel="voice",
                conversation_id="conv-a04",
                intent_id="book-1",
                bearer_token=session.access_token,
                actor_id=session.actor_id,
            )

            offer = await workflow.offer_slots(
                client,
                ctx,
                enrollment_id=ENROLLMENT_ID,
                date="2027-01-04",
                from_time="07:00",
                to_time="10:00",
            )
            assert "s_7b" in offer.text

            proposal = workflow.propose_action(
                ctx,
                action="book_lesson",
                arguments={
                    "enrollment_id": str(ENROLLMENT_ID),
                    "slot_id": "s_7b",
                    "pickup_requested": True,
                },
                summary="Book s_7b at 07:00 IST.",
            )
            assert proposal.awaiting_confirmation is True
            assert proposal.confirmation_token is not None

            # Expired confirmation is rejected (> 120s).
            clock.advance(121.0)
            with pytest.raises(ConfirmationError):
                await workflow.confirm_and_execute(
                    client, ctx, token=proposal.confirmation_token
                )

            # Re-propose and confirm within 2 minutes.
            proposal2 = workflow.propose_action(
                ctx,
                action="book_lesson",
                arguments={
                    "enrollment_id": str(ENROLLMENT_ID),
                    "slot_id": "s_7b",
                    "pickup_requested": True,
                },
                summary="Book s_7b at 07:00 IST.",
            )
            executed = await workflow.confirm_and_execute(
                client, ctx, token=proposal2.confirmation_token
            )
            assert executed.booking_result is not None
            assert executed.booking_result.outcome == "booked"

            # Replaying confirmation does not repeat the mutation.
            with pytest.raises(ConfirmationError):
                await workflow.confirm_and_execute(
                    client, ctx, token=proposal2.confirmation_token
                )

    asyncio.run(run())


def test_move_and_cancel_version_conflict_and_groq_fallback() -> None:
    workflow = ConversationWorkflow()

    async def run() -> None:
        transport = FixtureMockTransport(CONTRACTS_DIR)
        async with ThirdGearClient(_make_settings(), transport=transport) as client:
            session = await client.exchange_agent_session(
                AgentSessionRequest(
                    channel="voice",
                    phone="+919876543210",
                    code="654321",
                )
            )
            ctx = RequestContext(
                channel="voice",
                conversation_id="conv-move",
                intent_id="move-1",
                bearer_token=session.access_token,
                actor_id=session.actor_id,
            )

            # Stale version returns conflict without losing original lesson.
            move_prop = workflow.propose_action(
                ctx,
                action="move_lesson",
                arguments={
                    "booking_id": str(BOOKING_ID),
                    "slot_id": "s_7b",
                    "expected_version": 99,
                },
                expected_version=99,
                summary="Move lesson.",
            )
            move_res = await workflow.confirm_and_execute(
                client, ctx, token=move_prop.confirmation_token
            )
            assert move_res.booking_result is not None
            assert move_res.booking_result.outcome == "conflict"
            assert move_res.booking_result.error_code == "STALE_VERSION"

            # Valid cancel at version 1 succeeds.
            ctx_cancel = ctx.model_copy(update={"intent_id": "cancel-1"})
            cancel_prop = workflow.propose_action(
                ctx_cancel,
                action="cancel_lesson",
                arguments={
                    "booking_id": str(BOOKING_ID),
                    "expected_version": 1,
                    "accepted_credit_cost": 0,
                },
                expected_version=1,
                summary="Cancel lesson (0 credits lost).",
            )
            cancel_res = await workflow.confirm_and_execute(
                client, ctx_cancel, token=cancel_prop.confirmation_token
            )
            assert cancel_res.booking_result is not None
            assert cancel_res.booking_result.outcome == "cancelled"

            # Groq outage falls back to backend catalogue menu.
            fallback = await workflow.fallback_on_groq_outage(
                client, GroqAllCoolingDownError(12.0)
            )
            assert "Two-Wheeler" in fallback.text
            assert "12s" in fallback.text

    asyncio.run(run())


def test_voice_session_manager_handles_token_expiry_and_hangup() -> None:
    mgr = VoiceSessionManager(room_id="room-99")
    mgr.identity.set_phone("+919876543210")
    mgr.identity.state.verified = True
    mgr.identity.state.bearer_token = "old-token"

    msg = mgr.handle_api_error(
        ApiClientError(status_code=401, code="TOKEN_EXPIRED", message="Expired")
    )
    assert "expired" in msg.lower()
    assert mgr.identity.state.verified is False

    mgr.on_user_barge_in()
    assert mgr.interrupted is True
    mgr.on_hangup()
    assert mgr.identity.state.phone is None
