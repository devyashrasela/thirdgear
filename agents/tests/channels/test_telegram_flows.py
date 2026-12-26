"""Button flows, enquiry capture, free text and the response shapes the API really sends."""

import asyncio
import base64
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import httpx

from shared.channels.events import IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.settings import AgentSettings
from shared.tools.identity import actor_from_token, open_session
from shared.tools.leads import normalize_phone
from shared.tools.learner import progress
from shared.workflows.graph import ConversationWorkflow
from shared.workflows.intent import IntentRouter, keyword_intent
from telegram_bot.adapter import TelegramAdapter, handle_telegram_event
from telegram_bot.notifications import NotificationDeliveryWorker
from telegram_bot.sessions import BotSessions

IST = timezone(timedelta(hours=5, minutes=30))
USER_ID = str(uuid4())
COURSE_ID = str(uuid4())
ENROLLMENT_ID = str(uuid4())
BOOKING_ID = str(uuid4())
# Real slot IDs are far longer than Telegram's 64 byte button limit.
SLOT_ID = f"1798764300.{uuid4()}.{uuid4()}"
TOKEN = (
    "h."
    + base64.urlsafe_b64encode(json.dumps({"sub": USER_ID}).encode()).decode().rstrip("=")
    + ".s"
)


class FakeApi:
    """Answers with the shapes produced by backend/app/routers."""

    def __init__(self) -> None:
        self.writes: list[tuple[str, dict, str | None]] = []
        self.fail_next_write = False
        self.linked = True
        starts = datetime.now(IST).replace(hour=10, minute=0, second=0, microsecond=0)
        starts += timedelta(days=2)
        self.booking = {
            "id": BOOKING_ID,
            "status": "scheduled",
            "version": 3,
            "kind": "lesson",
            "starts_at": starts.isoformat(),
            "ends_at": (starts + timedelta(minutes=45)).isoformat(),
            "instructor_name": "Priya",
            "vehicle_label": "Car 3",
            "credit_cost": 0,
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v1")
        body = json.loads(request.content) if request.content else {}
        if path == "/agent/session":
            if not self.linked:
                error = {"code": "LINK_REQUIRED", "message": "Link your account."}
                return httpx.Response(401, json={"error": error})
            return httpx.Response(200, json={"access_token": TOKEN})
        if request.method == "POST":
            if self.fail_next_write:
                self.fail_next_write = False
                raise httpx.ReadTimeout("slow")
            self.writes.append((path, body, request.headers.get("idempotency-key")))
            if path == "/enquiries":
                return httpx.Response(201, json={"id": str(uuid4()), "stage": "new"})
            if path == "/assistance":
                return httpx.Response(201, json={"id": str(uuid4()), "status": "queued"})
            return httpx.Response(201, json={**self.booking, "remaining_unreserved": 6})
        course = {
            "id": COURSE_ID,
            "name": "Car Learner",
            "fee_paise": 750000,
            "lesson_minutes": 45,
            "lessons": 20,
            "vehicle_class": "car",
            "description": "20 lessons",
        }
        slot = {
            "slot_id": SLOT_ID,
            "starts_at": self.booking["starts_at"],
            "ends_at": self.booking["ends_at"],
            "instructor_name": "Priya",
            "vehicle_label": "Car 3",
        }
        credits = {"total": 20, "reserved": 1, "consumed": 12, "remaining_unreserved": 7}
        answers = {
            "/courses": {"items": [course], "total": 1, "page": 1, "page_size": 20},
            "/me/enrollments": {
                "items": [
                    {"id": ENROLLMENT_ID, "course": "Car Learner", "credit_summary": credits}
                ]
            },
            "/me/profile": {"id": str(uuid4()), "name": "Asha", "phone": "+919876543210"},
            "/me/progress": {
                "items": [
                    {
                        "kind": "lesson",
                        "starts_at": "2026-12-01T07:00:00+05:30",
                        "feedback": {"notes": "Stalled twice", "skill": "Hill start", "level": 2},
                    },
                    {"kind": "trial", "starts_at": "2026-11-01T07:00:00+05:30", "feedback": {}},
                ],
                "practice": [{"data": {"score": 3, "total": 4, "ready": True}}],
            },
            "/me/billing": {
                "charged_paise": 1050000,
                "paid_paise": 500000,
                "due_paise": 550000,
                "charges": [
                    {
                        "data": {
                            "amount_paise": 1050000,
                            "government_paise": 100000,
                            "gst_paise": 0,
                            "description": "Car + Licence",
                        }
                    }
                ],
                "payments": [{"data": {"amount_paise": 500000, "method": "upi"}}],
            },
            "/availability": {"slots": [slot]},
            "/me/invoices": {"items": [{"id": str(uuid4()), "due_paise": 550000}]},
            "/bookings": {"items": [self.booking]},
            f"/bookings/{BOOKING_ID}": self.booking,
            f"/bookings/{BOOKING_ID}/slots": {"slots": [slot]},
        }
        return httpx.Response(200, json=answers[path])


class Chat:
    def __init__(self, api: FakeApi) -> None:
        self.api = api
        self.workflow = ConversationWorkflow()
        self.sessions = BotSessions()
        self.count = 0
        self.client = ThirdGearClient(
            AgentSettings(api_mode="http", api_base_url="http://test/api/v1"),
            transport=httpx.MockTransport(api),
        )

    async def say(self, text: str = "", *, button: str | None = None) -> Reply:
        self.count += 1
        event = IncomingEvent(
            external_user_id="9",
            conversation_id="9",
            event_id=str(self.count),
            text=text,
            action_token=button,
        )
        reply = await handle_telegram_event(
            event, self.client, workflow=self.workflow, sessions=self.sessions
        )
        assert all(len(data.encode()) <= 64 for _, data in reply.choices)
        return reply

    async def press(self, reply: Reply, label: str) -> Reply:
        data = next(data for text, data in reply.choices if label in text)
        return await self.say(button=data)


def test_book_flow_confirms_once_and_survives_a_timeout() -> None:
    async def run() -> None:
        api = FakeApi()
        chat = Chat(api)
        days = await chat.say("/book")
        windows = await chat.say(button=days.choices[2][1])
        slots = await chat.press(windows, "Morning")
        pickup = await chat.press(slots, "Priya")
        proposal = await chat.press(pickup, "Home pick-up")
        assert "7 left" in proposal.text and not api.writes

        api.fail_next_write = True
        unsure = await chat.press(proposal, "Yes, confirm")
        assert "could not confirm" in unsure.text
        booked = await chat.press(unsure, "Try again")
        assert "Lesson booked" in booked.text
        assert len(api.writes) == 1
        path, body, key = api.writes[0]
        assert path == "/bookings" and key
        assert body == {
            "enrollment_id": ENROLLMENT_ID,
            "slot_id": SLOT_ID,
            "pickup_requested": True,
        }
        again = await chat.press(proposal, "Yes, confirm")
        assert "no pending action" in again.text.lower() and len(api.writes) == 1

    asyncio.run(run())


def test_move_and_cancel_flows_send_the_current_version() -> None:
    async def run() -> None:
        api = FakeApi()
        chat = Chat(api)
        lessons = await chat.say("/move")
        days = await chat.say(button=lessons.choices[0][1])
        windows = await chat.say(button=days.choices[2][1])
        slots = await chat.press(windows, "Morning")
        proposal = await chat.press(slots, "Priya")
        await chat.press(proposal, "Yes, confirm")
        path, body, _ = api.writes[-1]
        assert path == f"/bookings/{BOOKING_ID}/reschedule"
        assert body["expected_version"] == 3 and body["slot_id"] == SLOT_ID

        lessons = await chat.say("/cancel")
        proposal = await chat.say(button=lessons.choices[0][1])
        assert "No lesson is lost" in proposal.text
        done = await chat.press(proposal, "Yes, confirm")
        assert "cancelled" in done.text
        path, body, _ = api.writes[-1]
        assert path == f"/bookings/{BOOKING_ID}/cancel"
        assert body["expected_version"] == 3 and body["accepted_credit_cost"] == 0

    asyncio.run(run())


def test_refusing_a_proposal_writes_nothing() -> None:
    async def run() -> None:
        api = FakeApi()
        chat = Chat(api)
        lessons = await chat.say("cancel my lesson")
        proposal = await chat.say(button=lessons.choices[0][1])
        await chat.press(proposal, "No, leave it")
        late = await chat.press(proposal, "Yes, confirm")
        assert "no pending action" in late.text.lower() and not api.writes

    asyncio.run(run())


def test_enquiry_collects_everything_and_needs_consent() -> None:
    async def run() -> None:
        api = FakeApi()
        api.linked = False
        chat = Chat(api)
        courses = await chat.say("I want to join")
        await chat.press(courses, "Car Learner")
        await chat.say("Meera Joshi")
        licence = await chat.say("98765 43210")
        await chat.press(licence, "Learner's licence")
        trial = await chat.say("01-12-2026")
        pickup = await chat.press(trial, "Yes, a trial")
        assert pickup.text.startswith("Where")
        await chat.say("Kothrud, near the bus stand")
        instructor = await chat.say("weekdays 7 AM")
        consent = await chat.press(instructor, "Woman instructor")
        assert "May we save" in consent.text and not api.writes
        saved = await chat.press(consent, "Yes, send")
        assert "enquiry is saved" in saved.text

        _, body, _ = api.writes[0]
        assert body["phone"] == "+919876543210"
        assert body["pickup"] == "Kothrud, near the bus stand"
        assert body["learner_licence_issued_on"] == "2026-12-01"
        assert body["licence_holder"] is False and body["source"] == "telegram"
        for expected in ("trial lesson", "weekdays 7 AM", "woman instructor"):
            assert expected in body["notes"]
        expired = await chat.press(consent, "Yes, send")
        assert "expired" in expired.text and len(api.writes) == 1

    asyncio.run(run())


def test_callback_needs_a_clear_yes() -> None:
    async def run() -> None:
        api = FakeApi()
        api.linked = False
        chat = Chat(api)
        ask = await chat.say("9876543210")
        assert not api.writes
        await chat.press(ask, "Yes, call me")
        await chat.say("/human")
        await chat.say("09876543210")
        assert [body["contact"] for _, body, _ in api.writes] == ["+919876543210"] * 2
        guest = await chat.say("/book")
        assert "not linked" in guest.text

    asyncio.run(run())


def test_learner_records_show_countdown_readiness_and_bills() -> None:
    async def run() -> None:
        chat = Chat(FakeApi())
        text = (await chat.say("how is my progress?")).text
        assert "1/20" in text and "Left to book: 7" in text
        assert "Hill start 2/5" in text and "ready for the test" in text
        bill = (await chat.say("/balance")).text
        assert "GST invoices: 1" in bill
        assert "government fee ₹1,000" in bill and "(upi)" in bill and "Due: ₹5,500" in bill
        assert "Priya, Car 3" in (await chat.say("/lessons")).text
        context = await open_session(
            chat.client,
            channel="voice",
            external="+919876543210",
            conversation_id="c",
            intent_id="i",
            code="123456",
        )
        assert context.actor_id == UUID(USER_ID)
        assert (await progress(chat.client, context)).test_ready is True

    asyncio.run(run())


def test_token_subject_and_phone_helpers() -> None:
    assert actor_from_token(TOKEN) == UUID(USER_ID)
    assert actor_from_token("scoped-tok-1") is None
    assert normalize_phone("+91 98765-43210") == "+919876543210"
    assert normalize_phone("919876543210") == "+919876543210"


def test_intent_router_uses_groq_and_falls_back_to_keywords() -> None:
    seen: list[str] = []

    def groq(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["messages"][1]["content"])
        if len(seen) > 1:
            return httpx.Response(429, headers={"retry-after": "30"})
        content = json.dumps({"intent": "balance"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    async def run() -> None:
        router = IntentRouter(
            AgentSettings(groq_api_keys="k1"), transport=httpx.MockTransport(groq)
        )
        assert await router.select("kitne paise baaki hai 9876543210") == "balance"
        assert "9876543210" not in seen[0]
        assert await router.select("cancel my lesson") == "cancel"

    asyncio.run(run())
    assert keyword_intent("book a lesson") == "book"


def test_blocked_user_is_not_retried_until_they_write_again() -> None:
    from telegram_bot.adapter import RecipientBlockedError

    attempts: list[str] = []
    acks: list[bool] = []

    async def send(chat_id, text, choices) -> bool:
        attempts.append(chat_id)
        raise RecipientBlockedError

    def api(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/claim"):
            item = {"id": str(UUID(int=1)), "external": "9", "message": "Reminder"}
            return httpx.Response(200, json={"items": [item]})
        acks.append(json.loads(request.content)["delivered"])
        return httpx.Response(200, json={"status": "pending"})

    async def run() -> None:
        adapter = TelegramAdapter(send_fn=send)
        async with ThirdGearClient(
            AgentSettings(api_mode="http"), transport=httpx.MockTransport(api)
        ) as client:
            worker = NotificationDeliveryWorker(client, adapter)
            await worker.process_once()
            await worker.process_once()

    asyncio.run(run())
    assert attempts == ["9"] and acks == [False]


class LostReplies(FakeApi):
    """Records the key of every write, and loses the reply to the first one."""

    def __init__(self) -> None:
        super().__init__()
        self.keys: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = request.headers.get("idempotency-key")
        response = super().__call__(request)
        if key:
            self.keys.append(key)
            if len(self.keys) == 1:
                raise httpx.ReadTimeout("reply lost")
        return response


def test_callback_retry_reuses_its_key_by_button_or_typing() -> None:
    async def run(typed: bool) -> None:
        api = LostReplies()
        api.linked = False
        chat = Chat(api)
        await chat.say("/human")
        failed = await chat.say("9876543210")
        assert "could not confirm" in failed.text
        done = await (chat.say("9876543210") if typed else chat.press(failed, "Try again"))
        assert "call you back" in done.text
        assert len(api.keys) == 2 and api.keys[0] == api.keys[1]
        await chat.say("/human")
        await chat.say("9876543210")
        assert api.keys[2] != api.keys[1]

    asyncio.run(run(typed=True))
    asyncio.run(run(typed=False))


def test_cancel_retry_reuses_its_key() -> None:
    async def run() -> None:
        api = LostReplies()
        chat = Chat(api)
        choose = await chat.say("/cancel")
        proposal = await chat.say(button=choose.choices[0][1])
        failed = await chat.press(proposal, "Yes, confirm")
        await chat.press(failed, "Try again")
        assert len(api.keys) == 2 and api.keys[0] == api.keys[1]

    asyncio.run(run())


def test_unusable_model_replies_fall_back_to_keywords() -> None:
    async def run() -> None:
        for body in (
            {"choices": []},
            {"choices": [{"message": {"content": None}}]},
            {"choices": [{"message": {"content": "[]"}}]},
        ):
            router = IntentRouter(
                AgentSettings(groq_api_keys="k1"),
                transport=httpx.MockTransport(lambda _, body=body: httpx.Response(200, json=body)),
            )
            assert await router.select("cancel my lesson") == "cancel"

    asyncio.run(run())
