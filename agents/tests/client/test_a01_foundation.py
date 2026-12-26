"""Tests for A01 agent foundation: fixture parsing, mock transport, and booking flow."""

import asyncio
import json
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.mock import FixtureMockTransport
from shared.client.schemas import CreateBookingRequest
from shared.settings import AgentSettings
from shared.tools.lessons import book_selected_slot

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts" / "examples"


def _make_mock_settings() -> AgentSettings:
    return AgentSettings(
        api_base_url="http://mock.local/api/v1",
        api_mode="mock",
        contracts_dir=CONTRACTS_DIR,
    )


def test_health_and_list_courses_from_fixtures() -> None:
    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            health = await client.get_health()
            assert health.status == "ok"

            courses = await client.list_courses()
            assert courses.total == 4
            assert len(courses.items) == 4
            assert courses.items[0].name == "Two-Wheeler"
            assert courses.items[0].fee_paise == 350000
            assert courses.items[3].pricing_unit == "lesson"
            assert courses.items[3].included_road_lessons is None

    asyncio.run(run())


def test_availability_to_booking_success_and_idempotent_replay() -> None:
    query = json.loads((CONTRACTS_DIR / "getAvailability" / "query.json").read_text("utf-8"))
    enrollment_id = UUID(query["enrollment_id"])

    async def run() -> None:
        async with ThirdGearClient(_make_mock_settings()) as client:
            availability = await client.get_availability(
                enrollment_id=enrollment_id,
                date=query["date"],
                from_time=query["from"],
                to_time=query["to"],
                bearer_token="test-learner-token",
            )
            assert len(availability.slots) == 1
            selected = availability.slots[0]
            assert selected.slot_id == "s_7b"

            result = await book_selected_slot(
                client,
                enrollment_id=enrollment_id,
                slot_id=selected.slot_id,
                pickup_requested=True,
                bearer_token="test-learner-token",
                idempotency_key="intent-a01-1",
            )
            assert result.outcome == "booked"
            assert result.needs_fresh_search is False
            assert result.booking is not None
            assert result.booking.status == "scheduled"
            assert result.booking.version == 1
            assert result.booking.remaining_unreserved == 7
            assert "Lesson booked" in result.message

            # Replaying the exact same idempotency key and payload returns the same 201 booking.
            replay = await client.create_booking(
                CreateBookingRequest(
                    enrollment_id=enrollment_id,
                    slot_id=selected.slot_id,
                    pickup_requested=True,
                ),
                bearer_token="test-learner-token",
                idempotency_key="intent-a01-1",
            )
            assert replay.id == result.booking.id

            # Reusing the same idempotency key with a different payload returns 409 KEY_REUSED.
            with pytest.raises(ApiClientError) as exc_info:
                await client.create_booking(
                    CreateBookingRequest(
                        enrollment_id=enrollment_id,
                        slot_id=selected.slot_id,
                        pickup_requested=False,
                    ),
                    bearer_token="test-learner-token",
                    idempotency_key="intent-a01-1",
                )
            assert exc_info.value.status_code == 409
            assert exc_info.value.code == "KEY_REUSED"

    asyncio.run(run())


def test_booking_conflict_identifies_slot_unavailable_and_offers_fresh_search() -> None:
    query = json.loads((CONTRACTS_DIR / "getAvailability" / "query.json").read_text("utf-8"))
    enrollment_id = UUID(query["enrollment_id"])

    async def run() -> None:
        transport = FixtureMockTransport(CONTRACTS_DIR)
        async with ThirdGearClient(_make_mock_settings(), transport=transport) as client:
            availability = await client.get_availability(
                enrollment_id=enrollment_id,
                date=query["date"],
                from_time=query["from"],
                to_time=query["to"],
                bearer_token="test-learner-token",
            )
            selected_slot_id = availability.slots[0].slot_id

            # Simulate another learner taking the slot before confirmation completes.
            transport.mark_slot_unavailable(selected_slot_id)

            result = await book_selected_slot(
                client,
                enrollment_id=enrollment_id,
                slot_id=selected_slot_id,
                pickup_requested=True,
                bearer_token="test-learner-token",
                idempotency_key="intent-a01-conflict",
            )
            assert result.outcome == "conflict"
            assert result.error_code == "SLOT_UNAVAILABLE"
            assert result.needs_fresh_search is True
            assert result.booking is None
            assert "search availability again" in result.message.lower()

    asyncio.run(run())


def test_http_mode_never_falls_back_to_fixtures_on_failure() -> None:
    class FailingTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused", request=request)

    async def run() -> None:
        settings = AgentSettings(
            api_base_url="http://127.0.0.1:9/api/v1",
            api_mode="http",
            contracts_dir=CONTRACTS_DIR,
        )
        async with ThirdGearClient(settings, transport=FailingTransport()) as client:
            with pytest.raises(httpx.ConnectError):
                await client.list_courses()

    asyncio.run(run())
