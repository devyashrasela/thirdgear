"""Offline voice checks: keypad verification, language, confirmation gate, hangup.

Uses the shared mock API and a scripted model. No LiveKit server or provider key.
"""

import asyncio
import json
from pathlib import Path

import httpx
from livekit.agents import AgentSession, APIConnectOptions, APIStatusError, llm
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS

from shared.client.api import ThirdGearClient
from shared.client.mock import FixtureMockTransport
from shared.providers.groq_llm import PooledGroqLLM
from shared.settings import AgentSettings
from voice.agent import ReceptionistAgent, build_tools
from voice.controller import CallController
from voice.language import PHRASES, confirmation_reply, redact_codes

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "examples"
CALLER = "+919876543210"
CODE = "654321"


class Spoken:
    def __init__(self) -> None:
        self.done_flag, self.interrupted = True, False

    def done(self) -> bool:
        return self.done_flag


class Recorder(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.api = FixtureMockTransport(CONTRACTS)
        self.requests: list[httpx.Request] = []

    async def handle_async_request(self, request):
        self.requests.append(request)
        return await self.api.handle_async_request(request)

    def writes(self, suffix: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "POST" and r.url.path.endswith(suffix)]


def settings(**extra) -> AgentSettings:
    return AgentSettings(
        _env_file=None,
        api_base_url="http://mock.local/api/v1",
        api_mode="mock",
        agent_service_key="test-key",
        contracts_dir=CONTRACTS,
        **extra,
    )


def make(caller: str | None = CALLER, **kwargs):
    transport = Recorder()
    said: list[str] = []
    handles: list[Spoken] = []

    def say(text):
        said.append(text)
        handles.append(Spoken())
        return handles[-1]

    client = ThirdGearClient(settings(), transport=transport)
    call = CallController(client, room_name="tg-call-1", say=say, caller_number=caller, **kwargs)
    return call, transport, said, handles


async def key_in(call: CallController, digits: str) -> None:
    for digit in digits:
        call.handle_dtmf(digit)
    await call.drain()


def names(call) -> set[str]:
    return {tool.info.name for tool in build_tools(call)}


def test_keypad_verification_unlocks_private_tools() -> None:
    async def run():
        call, transport, said, _ = make()
        assert "my_balance" not in names(call)
        assert await call.run_tool("my_balance") is None
        assert said[-1] == PHRASES["hi"]["enter_code"]

        await key_in(call, "111111")
        assert not call.verified and said[-1] == PHRASES["hi"]["bad_code"]
        await key_in(call, "12*" + CODE)
        assert call.verified and said[-1] == PHRASES["hi"]["verified"]
        assert "my_balance" in names(call)
        body = json.loads(transport.writes("/agent/session")[-1].content)
        assert body == {"external": CALLER, "code": CODE}
        assert "2500 rupees" in await call.run_tool("my_balance")
        assert "code=" not in repr(call.identity.state)

    asyncio.run(run())


def test_without_sip_number_each_call_gets_its_own_identifier() -> None:
    first, second = make(caller=None)[0], make(caller=None)[0]
    assert first.identity.state.phone.startswith("call-tg-call-1-")
    assert first.identity.state.phone != second.identity.state.phone


def test_spoken_code_never_reaches_the_model() -> None:
    call, transport, said, _ = make()
    call.start_verification()
    assert call.handle_utterance("मेरा कोड 6 5 4 3 2 1 है") is None
    assert said[-1] == PHRASES["hi"]["code_by_keypad"]
    assert not transport.writes("/agent/session")
    assert redact_codes("call me on 98765 43210")[1] is False


def test_expired_token_is_renewed_silently() -> None:
    async def run():
        call, transport, _, _ = make()
        await key_in(call, CODE)
        transport.api._issued_tokens.clear()
        assert "rupees" in await call.run_tool("my_balance")
        assert len(transport.writes("/agent/session")) == 2

    asyncio.run(run())


def test_language_switch_changes_speech_and_tts() -> None:
    switched: list[str] = []
    call, _, said, _ = make(on_language_change=switched.append)
    assert call.language == "hi"
    assert "Marathi" in call.set_language("mr")
    call.start_verification()
    assert said[-1] == PHRASES["mr"]["enter_code"] and switched == ["mr"]
    call.set_language("English")
    assert call.language == "en"
    call.set_language("fr")
    assert call.language == "en"


def test_yes_and_no_detection() -> None:
    for text in ("haan", "हाँ, बुक कर दीजिए", "हो करा", "yes please", "ठीक है"):
        assert confirmation_reply(text) == "yes", text
    for text in ("नहीं", "no", "नको", "cancel"):
        assert confirmation_reply(text) == "no", text
    for text in ("haan lekin kal", "नहीं कल का बताइए", "कितना लगेगा", "do", ""):
        assert confirmation_reply(text) == "other", text
    assert confirmation_reply("yes cancel it", cancelling=True) == "yes"


async def verified_with_slot():
    call, transport, said, handles = make()
    await key_in(call, CODE)
    offered = json.loads(await call.run_tool("find_slots", date_iso="2026-12-28"))
    assert await call.run_tool("book_slot", slot_ref=offered["free"][0]["ref"]) is None
    return call, transport, said, handles


def test_booking_waits_for_a_heard_yes_and_writes_once() -> None:
    async def run():
        call, transport, said, handles = await verified_with_slot()
        assert not transport.writes("/bookings")
        assert PHRASES["hi"]["ask_confirm"] in said[-1]

        handles[-1].interrupted = True  # answered over the read-back
        assert call.handle_utterance("हाँ") is None
        await call.drain()
        assert not transport.writes("/bookings")

        assert call.handle_utterance("हाँ") is None
        assert call.handle_utterance("हाँ") is None  # impatient repeat
        await call.drain()
        assert len(transport.writes("/bookings")) == 1
        assert said[-1].startswith("हो गया")
        assert call.handle_utterance("हाँ") == "हाँ"  # nothing left to confirm

    asyncio.run(run())


def test_correction_and_refusal_discard_the_offer() -> None:
    async def run():
        call, transport, _, _ = await verified_with_slot()
        assert call.handle_utterance("शाम को चाहिए") == "शाम को चाहिए"
        call.handle_dtmf("1")
        await call.drain()
        assert not transport.writes("/bookings")

        call, transport, said, _ = await verified_with_slot()
        call.handle_dtmf("2")
        await call.drain()
        assert said[-1] == PHRASES["hi"]["declined"] and not transport.writes("/bookings")

    asyncio.run(run())


def test_cancel_reads_cost_then_keypad_one_executes() -> None:
    async def run():
        call, transport, said, _ = make()
        await key_in(call, CODE)
        lessons = json.loads(await call.run_tool("my_lessons"))
        await call.run_tool("cancel_lesson", lesson_ref=lessons[0]["ref"])
        assert "कोई लेसन नहीं कटेगी" in said[-1] and not transport.writes("/cancel")
        await key_in(call, "1")
        assert len(transport.writes("/cancel")) == 1

    asyncio.run(run())


def test_enquiry_and_callback_need_consent_and_indian_number() -> None:
    async def run():
        call, transport, said, _ = make()
        await call.run_tool("list_courses")
        refused = await call.run_tool(
            "create_enquiry", name="Ravi", course_ref="C1", phone="+14155550100"
        )
        assert "Indian" in refused
        assert "name" in await call.run_tool("create_enquiry", name="[Awaiting]", course_ref="C1")
        assert await call.run_tool("create_enquiry", name="Ravi", course_ref="C1") is None
        assert "3 2 1 0" in said[-1] and not transport.writes("/enquiries")
        call.handle_utterance("हाँ")
        await call.drain()
        sent = json.loads(transport.writes("/enquiries")[0].content)
        assert sent["phone"] == CALLER and sent["source"] == "phone" and sent["consent"]

        call.handle_dtmf("0")
        assert not transport.writes("/assistance")
        await key_in(call, "1")
        assert len(transport.writes("/assistance")) == 1

    asyncio.run(run())


def test_hangup_clears_identity_and_pending_action() -> None:
    async def run():
        call, transport, said, _ = await verified_with_slot()
        await call.hangup()
        state = call.identity.state
        assert not call.verified and state.bearer_token is None and state.code is None
        assert call.workflow.get_state("tg-call-1").pending_confirmation is None
        count = len(said)
        call.handle_dtmf("1")
        await call.drain()
        assert len(said) == count and not transport.writes("/bookings")

    asyncio.run(run())


class Scripted(llm.LLM):
    """Returns queued replies: a str is speech, a (name, args) tuple is a tool call."""

    def __init__(self, replies, error: int | None = None) -> None:
        super().__init__()
        self.replies, self.error, self.seen = replies, error, []

    def chat(self, *, chat_ctx, tools=None, conn_options=DEFAULT_API_CONNECT_OPTIONS, **_):
        self.seen.append(
            (
                [t.info.name for t in tools or []],
                json.dumps(chat_ctx.to_dict(), ensure_ascii=False),
            )
        )
        return ScriptedStream(self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options)


class ScriptedStream(llm.LLMStream):
    async def _run(self) -> None:
        owner = self._llm
        if owner.error:
            raise APIStatusError("boom", status_code=owner.error, retryable=False)
        reply = owner.replies.pop(0)
        if isinstance(reply, str):
            delta = llm.ChoiceDelta(role="assistant", content=reply)
        else:
            call = llm.FunctionToolCall(
                name=reply[0], arguments=json.dumps(reply[1]), call_id=f"c{len(owner.seen)}"
            )
            delta = llm.ChoiceDelta(role="assistant", tool_calls=[call])
        self._event_ch.send_nowait(llm.ChatChunk(id="x", delta=delta))


def test_groq_adapter_rotates_past_a_rejected_key() -> None:
    async def run():
        clients = [Scripted([], error=401), Scripted(["ठीक है"])]
        model = PooledGroqLLM("a,b", model="m", client_factory=lambda s: clients[s.index])
        context = llm.ChatContext.empty()
        context.add_message(role="user", content="hello")
        stream = model.chat(chat_ctx=context, conn_options=APIConnectOptions())
        text = "".join([c.delta.content async for c in stream if c.delta])
        await stream.aclose()
        assert text == "ठीक है" and model.pool.healthy_key_count() == 1

    asyncio.run(run())


def test_agent_session_text_turns_with_console_code_and_tool_gate() -> None:
    async def run():
        model = Scripted([("start_verification", {}), ("my_balance", {}), "आपका बकाया 2500 है"])
        transport = Recorder()
        client = ThirdGearClient(settings(), transport=transport)
        async with AgentSession(llm=model) as session:
            call = CallController(
                client,
                room_name="console",
                say=session.say,
                caller_number=CALLER,
                on_identity_change=lambda: agent.refresh(),
            )
            agent = ReceptionistAgent(call, console=True)
            await session.start(agent)
            await session.run(user_input="मेरा बैलेंस बताइए")
            assert "my_balance" not in model.seen[0][0]

            await session.run(user_input=CODE)
            await call.drain()
            assert call.verified
            await session.run(user_input="अब बताइए")
            assert "my_balance" in model.seen[-1][0]
            assert "create_enquiry" not in model.seen[-1][0]
            assert all(CODE not in history for _, history in model.seen)
            history = json.dumps(session.history.to_dict(), ensure_ascii=False)
            assert CODE not in history

    asyncio.run(run())


def test_model_outage_speaks_fixed_phrase() -> None:
    async def run():
        call = make()[0]
        async with AgentSession(llm=Scripted([], error=500)) as session:
            await session.start(ReceptionistAgent(call))
            await session.run(user_input="नमस्ते")
            assert PHRASES["hi"]["llm_down"] in json.dumps(
                session.history.to_dict(), ensure_ascii=False
            )

    asyncio.run(run())


def test_common_spoken_answers() -> None:
    for text in ("कर दो", "kar do", "हाँ पक्का", "हाँ वही वाला", "हाँ चलेगा", "yes, that is fine"):
        assert confirmation_reply(text) == "yes", text
    for text in ("नहीं रहने दो", "no thanks", "नको राहू द्या"):
        assert confirmation_reply(text) == "no", text
    for text in ("दो", "वही वाला", "कर दो कल"):
        assert confirmation_reply(text) == "other", text


def test_dropped_offer_is_flagged_until_the_next_read_back() -> None:
    async def run():
        call, _, _, _ = await verified_with_slot()
        assert not call.unconfirmed
        assert call.handle_utterance("कितने lesson बचे हैं") is not None
        assert call.unconfirmed
        assert call.handle_utterance("हाँ") == "हाँ" and call.unconfirmed
        offered = json.loads(await call.run_tool("find_slots", date_iso="2026-12-28"))
        await call.run_tool("book_slot", slot_ref=offered["free"][0]["ref"])
        assert not call.unconfirmed

    asyncio.run(run())


def test_code_starting_with_one_does_not_confirm_an_earlier_offer() -> None:
    async def run():
        call, transport, _, _ = make()
        await call.run_tool("list_courses")
        await call.run_tool("create_enquiry", name="Ravi", course_ref="C1")
        call.start_verification()
        await key_in(call, "123456")
        assert not transport.writes("/enquiries")
        assert len(transport.writes("/agent/session")) == 1

    asyncio.run(run())


async def enquiry_with_lost_reply(monkeypatch):
    """The API saves the enquiry, but the first answer never arrives."""
    call, transport, said, _ = make()
    answer = transport.handle_async_request

    async def lose_first(request):
        response = await answer(request)
        if len(transport.writes("/enquiries")) == 1 and request.url.path.endswith("/enquiries"):
            raise httpx.ReadTimeout("reply lost")
        return response

    monkeypatch.setattr(call.client._client._transport, "handle_async_request", lose_first)
    await call.run_tool("list_courses")
    await call.run_tool("create_enquiry", name="Ravi", course_ref="C1")
    call.handle_utterance("हाँ")
    await call.drain()
    assert said[-1] == PHRASES["hi"]["uncertain"] and call.uncertain
    return call, transport, said


def test_question_after_a_lost_reply_keeps_the_key(monkeypatch) -> None:
    async def run():
        call, transport, said = await enquiry_with_lost_reply(monkeypatch)
        assert call.handle_utterance("क्या हुआ") == "क्या हुआ"
        assert call.uncertain and not call.unconfirmed

        model = Scripted(["देखती हूँ"])
        async with AgentSession(llm=model) as session:
            await session.start(ReceptionistAgent(call))
            await session.run(user_input="बताइए")
        assert "outcome of an earlier change is unknown" in model.seen[0][1]
        assert "nothing was booked" not in model.seen[0][1]

        await call.run_tool("create_enquiry", name="Ravi", course_ref="C1")
        call.handle_utterance("हाँ")
        await call.drain()
        sent = transport.writes("/enquiries")
        assert len(sent) == 2
        assert sent[0].headers["idempotency-key"] == sent[1].headers["idempotency-key"]
        assert said[-1] == PHRASES["hi"]["enquiry_done"] and not call.uncertain

        # A later, deliberate request is a new one.
        await call.run_tool("create_enquiry", name="Ravi", course_ref="C1")
        call.handle_utterance("हाँ")
        await call.drain()
        keys = [r.headers["idempotency-key"] for r in transport.writes("/enquiries")]
        assert keys[2] != keys[1]

    asyncio.run(run())


def test_refusal_after_a_lost_reply_does_not_claim_nothing_changed(monkeypatch) -> None:
    async def run():
        call, transport, said = await enquiry_with_lost_reply(monkeypatch)
        assert call.handle_utterance("नहीं") is None
        assert said[-1] == PHRASES["hi"]["left_unknown"]
        assert len(transport.writes("/enquiries")) == 1

    asyncio.run(run())


def test_questions_never_confirm() -> None:
    for text in ("Is it confirmed?", "is that right", "ok?", "सही है?", "कर दो?"):
        assert confirmation_reply(text) == "other", text
    assert confirmation_reply("no?") == "no"


def test_withheld_number_pressing_zero_is_asked_for_a_number() -> None:
    call, transport, said, _ = make(caller="anonymous")
    assert call.caller_number is None
    assert call.identity.state.phone.startswith("call-")
    call.handle_dtmf("0")
    assert said[-1] == PHRASES["hi"]["need_number"]
    assert not transport.writes("/assistance")


def test_long_callback_reason_fits_the_api_limit() -> None:
    async def run():
        call, transport, _, _ = make()
        assert await call.run_tool("request_callback", reason="x" * 400) is None
        await key_in(call, "1")
        assert len(json.loads(transport.writes("/assistance")[0].content)["reason"]) == 250

    asyncio.run(run())


def test_refresher_enquiry_needs_and_records_a_driving_licence() -> None:
    async def run():
        call, transport, said, _ = make(language="en")
        courses = json.loads(await call.run_tool("list_courses"))
        ref = next(c["ref"] for c in courses if c["name"] == "Refresher")
        details = {"name": "Ravi", "course_ref": ref}
        assert "driving licence" in await call.run_tool("create_enquiry", **details)
        assert await call.run_tool("create_enquiry", **details, has_driving_licence=True) is None
        assert "has a driving licence" in said[-1]
        call.handle_utterance("yes")
        await call.drain()
        assert json.loads(transport.writes("/enquiries")[0].content)["licence_holder"] is True

    asyncio.run(run())


def test_reworded_enquiry_retry_resends_the_original(monkeypatch) -> None:
    async def run():
        call, transport, said = await enquiry_with_lost_reply(monkeypatch)
        call.handle_utterance("क्या हुआ")
        await call.run_tool(
            "create_enquiry", name="ravi", course_ref="C1", notes="is nervous"
        )
        assert PHRASES["hi"]["retry_first"] in said[-1]  # the name's spelling changed
        call.handle_utterance("क्या हुआ")
        await call.run_tool(
            "create_enquiry", name="Ravi", course_ref="C1", preferred_time="evening"
        )
        assert "evening" not in said[-1] and PHRASES["hi"]["retry_first"] in said[-1]
        call.handle_utterance("हाँ")
        await call.drain()
        first, second = transport.writes("/enquiries")
        assert first.content == second.content
        assert first.headers["idempotency-key"] == second.headers["idempotency-key"]

    asyncio.run(run())


def test_enquiry_for_someone_else_after_a_lost_reply_is_new(monkeypatch) -> None:
    async def run():
        call, transport, said = await enquiry_with_lost_reply(monkeypatch)
        call.handle_utterance("क्या हुआ")
        await call.run_tool("create_enquiry", name="Neha", course_ref="C1")
        assert "Neha" in said[-1] and PHRASES["hi"]["retry_first"] not in said[-1]
        call.handle_utterance("हाँ")
        await call.drain()
        first, second = transport.writes("/enquiries")
        assert first.headers["idempotency-key"] != second.headers["idempotency-key"]
        assert call.uncertain  # Ravi's outcome is still unknown

    asyncio.run(run())


def test_reworded_callback_retry_resends_the_original(monkeypatch) -> None:
    async def run():
        call, transport, _, _ = make()
        answer = transport.handle_async_request

        async def lose_first(request):
            response = await answer(request)
            if len(transport.writes("/assistance")) == 1:
                raise httpx.ReadTimeout("reply lost")
            return response

        monkeypatch.setattr(call.client._client._transport, "handle_async_request", lose_first)
        for reason in ("Asked about fees", "Wants to know the fees"):
            await call.run_tool("request_callback", reason=reason)
            await key_in(call, "1")
            call.handle_utterance("क्या हुआ")
        first, second = transport.writes("/assistance")
        assert first.content == second.content
        assert first.headers["idempotency-key"] == second.headers["idempotency-key"]
        await call.hangup()
        assert not call._unresolved

    asyncio.run(run())
