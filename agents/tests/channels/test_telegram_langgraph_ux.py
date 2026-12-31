"""Tests for the 2-column Telegram keyboard layout and LangGraph hybrid turn flow."""

import asyncio
import json

import httpx

from shared.client.api import ThirdGearClient
from shared.settings import AgentSettings
from shared.workflows.intent import IntentRouter
from shared.workflows.telegram_graph import run_telegram_graph
from telegram_bot.main import build_inline_keyboard
from telegram_bot.sessions import ChatSession
from telegram_bot.turn import GUEST_MENU_CHOICES, LEARNER_MENU_CHOICES


def test_build_inline_keyboard_two_columns() -> None:
    assert build_inline_keyboard([]) == []

    even = [("A", "a"), ("B", "b"), ("C", "c"), ("D", "d")]
    rows = build_inline_keyboard(even)
    assert len(rows) == 2
    assert [b["text"] for b in rows[0]] == ["A", "B"]
    assert [b["text"] for b in rows[1]] == ["C", "D"]

    learner_rows = build_inline_keyboard(LEARNER_MENU_CHOICES)
    assert len(learner_rows) == 6
    assert all(len(row) == 2 for row in learner_rows[:-1])
    assert len(learner_rows[-1]) == 1

    guest_rows = build_inline_keyboard(GUEST_MENU_CHOICES)
    assert len(guest_rows) == 2
    assert len(guest_rows[0]) == 2
    assert len(guest_rows[1]) == 1


def test_chat_session_remember_bounds_history() -> None:
    session = ChatSession()
    session.remember("user", "   ")
    assert session.history == []
    for i in range(8):
        session.remember("user" if i % 2 == 0 else "assistant", f"msg-{i}")
    assert len(session.history) == 6
    assert [item["content"] for item in session.history] == [
        "msg-2",
        "msg-3",
        "msg-4",
        "msg-5",
        "msg-6",
        "msg-7",
    ]


def _public_api_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        if path == "/school":
            return httpx.Response(
                200,
                json={"name": "ThirdGear", "city": "Pune", "hours": "06:00-20:00"},
            )
        if path == "/courses":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "11111111-1111-1111-1111-111111111111",
                            "name": "Car Learner",
                            "fee_paise": 750000,
                            "lesson_minutes": 45,
                            "lessons": 20,
                            "vehicle_class": "car",
                        }
                    ],
                    "total": 1,
                    "page": 1,
                    "page_size": 20,
                },
            )
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "missing"}})

    return httpx.MockTransport(handler)


def test_langgraph_routes_action_and_unlink_guard() -> None:
    async def run() -> None:
        settings = AgentSettings(api_mode="http", groq_api_keys="")
        async with ThirdGearClient(settings, transport=_public_api_transport()) as client:
            action = await run_telegram_graph(
                text="I want to book a lesson tomorrow",
                client=client,
                settings=settings,
            )
            assert action["route"] == "action"
            assert action["command"] == "/book"

            class UnlinkRouter(IntentRouter):
                async def select(self, text: str) -> str:
                    return "unlink"

            unlink = await run_telegram_graph(
                text="disconnect my telegram please",
                client=client,
                router=UnlinkRouter(settings),
                settings=settings,
            )
            assert unlink["route"] == "unlink_guard"
            assert unlink["command"] is None
            assert "disconnect" in unlink["reply_text"].lower()

    asyncio.run(run())


def test_langgraph_conversational_reply_uses_facts_and_history() -> None:
    captured_payloads: list[dict] = []

    def groq_handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": "We are open from 06:00 to 20:00 in Pune."
                        }
                    }
                ]
            },
        )

    async def run() -> None:
        settings = AgentSettings(
            api_mode="http",
            groq_api_keys="test-key-1",
            groq_model="llama-3.3-70b-versatile",
        )
        async with ThirdGearClient(settings, transport=_public_api_transport()) as client:
            result = await run_telegram_graph(
                text="What about weekends?",
                client=client,
                settings=settings,
                history=[{"role": "user", "content": "Hello"}],
                groq_transport=httpx.MockTransport(groq_handler),
            )
            assert result["route"] == "conversational"
            assert result["command"] is None
            assert "06:00 to 20:00" in result["reply_text"]
            assert captured_payloads
            messages = captured_payloads[0]["messages"]
            assert "ThirdGear" in messages[0]["content"]
            assert any(m["content"] == "Hello" for m in messages)

    asyncio.run(run())


def test_langgraph_conversational_reply_falls_back_on_groq_error() -> None:
    def groq_error(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "15"}, text="rate limited")

    async def run() -> None:
        settings = AgentSettings(
            api_mode="http",
            groq_api_keys="test-key-1",
            groq_model="llama-3.3-70b-versatile",
        )
        async with ThirdGearClient(settings, transport=_public_api_transport()) as client:
            result = await run_telegram_graph(
                text="Tell me something about driving",
                client=client,
                settings=settings,
                groq_transport=httpx.MockTransport(groq_error),
            )
            assert result["route"] == "conversational"
            assert "Tap a button below" in result["reply_text"]

    asyncio.run(run())
