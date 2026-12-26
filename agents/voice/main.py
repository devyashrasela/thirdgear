"""LiveKit worker entrypoint: `python -m voice.main console|dev|start`."""

import asyncio
import logging
import sys
from pathlib import Path

import truststore
from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    cli,
)
from livekit.agents.voice.room_io import RoomOptions
from livekit.plugins import cartesia, deepgram, silero
from livekit.plugins.deepgram import stt_v2

from shared.client.api import ThirdGearClient
from shared.providers.groq_llm import PooledGroqLLM
from shared.settings import AgentSettings
from voice.agent import ReceptionistAgent
from voice.controller import CallController
from voice.language import speech_language

# Use the operating system's certificate store, as the API client already does.
truststore.inject_into_ssl()
# LiveKit reads LIVEKIT_* from the process environment.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger(__name__)

AGENT_NAME = "thirdgear-receptionist"
_TIME_WARNING_SECONDS = 30

# The plugin forwards language hints only for the unpinned alias, which still serves a
# model without Marathi. Let the pinned multilingual versions receive them too.
if hasattr(stt_v2, "_language_hint_applies"):
    stt_v2._language_hint_applies = lambda model: str(model).startswith("flux-general-multi")


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=prewarm)


def build_session(cfg: AgentSettings, vad) -> tuple[AgentSession, cartesia.TTS]:
    tts = cartesia.TTS(
        api_key=cfg.cartesia_api_key.get_secret_value(),
        model=cfg.cartesia_model,
        voice=cfg.cartesia_voice_id,
        language=speech_language(cfg.voice_default_language),
    )
    session = AgentSession(
        vad=vad,
        stt=deepgram.STTv2(
            api_key=cfg.deepgram_api_key.get_secret_value(),
            model=cfg.deepgram_model,
            language_hint=["hi", "mr", "en"],
            numerals=True,
            mip_opt_out=True,
            keyterm=["ThirdGear", "learner licence", "lesson", "booking", "pickup", "scooter"],
            eot_timeout_ms=3000,
        ),
        llm=PooledGroqLLM(cfg.groq_api_keys.get_secret_value(), model=cfg.groq_model),
        tts=tts,
        turn_handling={
            "turn_detection": "stt",
            "interruption": {"mode": "vad"},
            "preemptive_generation": {"enabled": False},
        },
        max_tool_steps=4,
        user_away_timeout=cfg.voice_idle_seconds,
    )
    return session, tts


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext) -> None:
    cfg = AgentSettings().for_voice()
    console = ctx.is_fake_job()
    client = ThirdGearClient(cfg)
    session, tts = build_session(cfg, ctx.proc.userdata["vad"])
    background: set[asyncio.Task] = set()
    agent: ReceptionistAgent | None = None
    ending = False

    def later(coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        background.add(task)
        task.add_done_callback(background.discard)
        return task

    def on_language(code: str) -> None:
        tts.update_options(language=speech_language(code))
        if agent:
            later(agent.refresh())

    async def on_identity() -> None:
        if agent:
            await agent.refresh()

    async def end_call(key: str) -> None:
        nonlocal ending
        if ending:
            return
        ending = True
        handle = controller.speak(key)
        if handle:
            try:
                await asyncio.wait_for(handle.wait_for_playout(), timeout=10)
            except TimeoutError:
                pass
        if console:
            session.shutdown()
        else:
            await ctx.delete_room()  # drops the SIP leg, which stops billed minutes
        ctx.shutdown(reason=key)

    controller = CallController(
        client,
        room_name=ctx.room.name,
        say=session.say,
        language=cfg.voice_default_language,
        on_identity_change=on_identity,
        on_language_change=on_language,
        on_end_call=lambda: later(end_call("goodbye")),
    )

    async def cleanup() -> None:
        current = asyncio.current_task()
        for task in list(background):
            if task is not current:
                task.cancel()
        await controller.hangup()
        await client.aclose()

    ctx.add_shutdown_callback(cleanup)

    async def time_limit() -> None:
        await asyncio.sleep(cfg.voice_max_call_seconds - _TIME_WARNING_SECONDS)
        controller.speak("time_warning")
        await asyncio.sleep(_TIME_WARNING_SECONDS)
        await end_call("time_up")

    idle: asyncio.Task | None = None

    def stop_idle() -> None:
        nonlocal idle
        if idle and not ending:
            idle.cancel()
            idle = None

    async def idle_check() -> None:
        controller.speak("still_there")
        await asyncio.sleep(cfg.voice_idle_seconds + 4)
        await end_call("idle_bye")

    @session.on("user_state_changed")
    def _user_state(ev) -> None:
        nonlocal idle
        if ev.new_state == "speaking":
            stop_idle()
        elif ev.new_state == "away" and not console and idle is None:
            idle = later(idle_check())

    await ctx.connect()

    if not console:
        caller = await ctx.wait_for_participant()
        controller.set_caller(caller.attributes.get("sip.phoneNumber"))

        @ctx.room.on("sip_dtmf_received")
        def _dtmf(event: rtc.SipDTMF) -> None:
            if event.participant and event.participant.identity != caller.identity:
                return
            stop_idle()
            session.interrupt()
            controller.handle_dtmf(event.digit)

        @ctx.room.on("participant_disconnected")
        def _left(participant: rtc.RemoteParticipant) -> None:
            if participant.identity == caller.identity:
                ctx.shutdown(reason="caller hung up")

    agent = ReceptionistAgent(controller, console=console)
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=RoomOptions(delete_room_on_close=True),
        record=False,  # transcripts hold personal details
    )
    controller.speak("greeting")

    async def preload() -> None:
        await controller.load_facts()
        await agent.refresh()

    later(preload())
    later(time_limit())


def missing_settings(cfg: AgentSettings) -> list[str]:
    def unset(secret) -> bool:
        value = secret.get_secret_value()
        return not value or "replace_with" in value

    required = {
        "DEEPGRAM_API_KEY": cfg.deepgram_api_key,
        "CARTESIA_API_KEY": cfg.cartesia_api_key,
        "GROQ_API_KEYS": cfg.groq_api_keys,
    }
    # Beside a Telegram token, AGENT_SERVICE_KEY is the bot's key and the API would
    # treat every call as Telegram.
    if cfg.telegram_bot_token.get_secret_value():
        required["VOICE_SERVICE_KEY"] = cfg.voice_service_key
    else:
        required["VOICE_SERVICE_KEY or AGENT_SERVICE_KEY"] = cfg.for_voice().agent_service_key
    return [name for name, secret in required.items() if unset(secret)]


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command in ("console", "dev", "start", "connect"):
        cfg = AgentSettings()
        missing = missing_settings(cfg)
        if missing:
            sys.exit(f"Set these in agents/.env first: {', '.join(missing)}")
        if cfg.api_mode != "http":
            logger.warning("API_MODE is mock: the voice agent will use fixture data.")
    cli.run_app(server)


if __name__ == "__main__":
    main()
