"""LiveKit agent: exposes controller actions as tools and gates every caller turn."""

import logging
from collections.abc import AsyncIterable
from datetime import datetime
from pathlib import Path

from livekit.agents import Agent, StopResponse, function_tool, llm

from voice.controller import CallController
from voice.language import IST, LANGUAGES, redact_codes

logger = logging.getLogger(__name__)

_PROMPT = Path(__file__).resolve().parents[1] / "shared" / "prompts" / "voice.md"
_HISTORY_ITEMS = 30
_UNCONFIRMED = (
    "The change offered earlier was not confirmed, so nothing was booked, moved, cancelled "
    "or recorded. Do not say it was. If the caller still wants it, call the tool again so "
    "the system reads it back."
)

_UNCERTAIN = (
    "The outcome of an earlier change is unknown: it may or may not have been saved. Never say "
    "it was or was not. For lessons, check with my_lessons. If the caller wants it tried again, "
    "call the same tool with the same details, which cannot save it twice. An enquiry or call "
    "back is retried as first given, so changed details are for the office to take on the call. "
    "Any other change that was offered but not confirmed was not made."
)


def build_instructions(controller: CallController) -> str:
    now = datetime.now(IST)
    status = (
        "The caller is verified. Private tools are available."
        if controller.verified
        else "The caller is NOT verified. For anything about their own account, lessons, "
        "money, progress, licence or documents, call start_verification."
    )
    return (
        f"{_PROMPT.read_text(encoding='utf-8')}\n\n"
        f"Current language: {LANGUAGES[controller.language]}.\n"
        f"Now in India: {now:%A %d %B %Y, %H:%M}. Today is {now:%Y-%m-%d}.\n"
        f"{status}"
        + (f"\n\nSchool facts (already looked up)\n{controller.facts}" if controller.facts else "")
    )


def build_tools(controller: CallController) -> list:
    """Tool list for the current identity. Private schemas are withheld until verified."""

    @function_tool
    async def school_info() -> str | None:
        """School name, city, opening hours and contact details."""
        return await controller.run_tool("school_info")

    @function_tool
    async def list_courses() -> str | None:
        """Courses with fees, lesson counts, vehicle type and refs."""
        return await controller.run_tool("list_courses")

    @function_tool
    async def set_language(language: str) -> str | None:
        """Switch the spoken language. Use when the caller asks for or starts speaking another.

        Args:
            language: "mix" for Hinglish, "hi" for Hindi, "mr" for Marathi, "en" for English.
        """
        return await controller.run_tool("set_language", language=language)

    @function_tool
    async def create_enquiry(
        name: str,
        course_ref: str,
        phone: str = "",
        has_learner_licence: bool | None = None,
        has_driving_licence: bool | None = None,
        preferred_time: str = "",
        pickup_area: str = "",
        trial_requested: bool = False,
        woman_instructor: bool = False,
        notes: str = "",
    ) -> str | None:
        """Prepare an enquiry from a new caller. The system reads it back and asks consent.

        Args:
            name: Caller or learner name.
            course_ref: Ref from list_courses, which also fixes the vehicle.
            phone: Leave empty to use the number they are calling from.
            has_learner_licence: Whether they already hold a learner's licence.
            has_driving_licence: Whether they already hold a full driving licence. Refresher needs one.
            preferred_time: When they want lessons.
            pickup_area: Area for home pick-up, empty if not wanted.
            trial_requested: They want a trial lesson first.
            woman_instructor: They prefer a woman instructor.
            notes: Anything else the office should know, such as nervousness.
        """
        return await controller.run_tool(
            "create_enquiry",
            name=name,
            course_ref=course_ref,
            phone=phone,
            has_learner_licence=has_learner_licence,
            has_driving_licence=has_driving_licence,
            preferred_time=preferred_time,
            pickup_area=pickup_area,
            trial_requested=trial_requested,
            woman_instructor=woman_instructor,
            notes=notes,
        )

    @function_tool
    async def request_callback(reason: str, phone: str = "") -> str | None:
        """Prepare a call back from the office. The system reads it back and asks consent.

        Args:
            reason: Short reason for the office.
            phone: Leave empty to use the number they are calling from.
        """
        return await controller.run_tool("request_callback", reason=reason, phone=phone)

    @function_tool
    async def start_verification() -> str | None:
        """Ask the caller to key in their 6-digit code. Never ask them to say it."""
        return await controller.run_tool("start_verification")

    @function_tool
    async def end_call() -> str | None:
        """Hang up. Only after the caller says goodbye or that they need nothing else."""
        return await controller.run_tool("end_call")

    tools = [school_info, list_courses, set_language, request_callback, end_call]
    if not controller.verified:
        # Enquiries are for new people; a verified learner is already on file.
        return [*tools, create_enquiry, start_verification]

    @function_tool
    async def my_account() -> str | None:
        """The learner's name, courses and lessons left."""
        return await controller.run_tool("my_account")

    @function_tool
    async def my_lessons() -> str | None:
        """Upcoming lessons with refs, and what cancelling would cost now."""
        return await controller.run_tool("my_lessons")

    @function_tool
    async def find_slots(
        date_iso: str,
        from_time: str = "06:00",
        to_time: str = "20:00",
        course_ref: str = "",
        woman_instructor: bool = False,
    ) -> str | None:
        """Free times for a new lesson on one day.

        Args:
            date_iso: YYYY-MM-DD.
            from_time: Earliest start, 24 hour HH:MM.
            to_time: Latest start, 24 hour HH:MM.
            course_ref: Ref from my_account, only needed with several courses.
            woman_instructor: Only women instructors.
        """
        return await controller.run_tool(
            "find_slots",
            date_iso=date_iso,
            from_time=from_time,
            to_time=to_time,
            course_ref=course_ref,
            woman_instructor=woman_instructor,
        )

    @function_tool
    async def find_move_slots(lesson_ref: str, date_iso: str) -> str | None:
        """Free times an existing lesson can move to on one day.

        Args:
            lesson_ref: Ref from my_lessons.
            date_iso: YYYY-MM-DD.
        """
        return await controller.run_tool(
            "find_move_slots", lesson_ref=lesson_ref, date_iso=date_iso
        )

    @function_tool
    async def book_slot(slot_ref: str, pickup_requested: bool = False) -> str | None:
        """Propose booking an offered time. The system reads it back and waits for yes.

        Args:
            slot_ref: Ref from find_slots.
            pickup_requested: Home pick-up wanted.
        """
        return await controller.run_tool(
            "book_slot", slot_ref=slot_ref, pickup_requested=pickup_requested
        )

    @function_tool
    async def move_lesson(lesson_ref: str, slot_ref: str) -> str | None:
        """Propose moving a lesson. The system reads it back and waits for yes.

        Args:
            lesson_ref: Ref from my_lessons.
            slot_ref: Ref from find_move_slots.
        """
        return await controller.run_tool("move_lesson", lesson_ref=lesson_ref, slot_ref=slot_ref)

    @function_tool
    async def cancel_lesson(lesson_ref: str) -> str | None:
        """Propose cancelling a lesson. The system reads the cost and waits for yes.

        Args:
            lesson_ref: Ref from my_lessons.
        """
        return await controller.run_tool("cancel_lesson", lesson_ref=lesson_ref)

    @function_tool
    async def my_progress() -> str | None:
        """Lessons done, instructor notes and practice test readiness."""
        return await controller.run_tool("my_progress")

    @function_tool
    async def my_balance() -> str | None:
        """Amount charged, paid and still due."""
        return await controller.run_tool("my_balance")

    @function_tool
    async def my_licence() -> str | None:
        """Licence stage, issue, eligibility and expiry dates."""
        return await controller.run_tool("my_licence")

    @function_tool
    async def my_documents() -> str | None:
        """Documents the office has not checked yet."""
        return await controller.run_tool("my_documents")

    return [
        *tools,
        my_account,
        my_lessons,
        find_slots,
        find_move_slots,
        book_slot,
        move_lesson,
        cancel_lesson,
        my_progress,
        my_balance,
        my_licence,
        my_documents,
    ]


class ReceptionistAgent(Agent):
    def __init__(self, controller: CallController, *, console: bool = False) -> None:
        super().__init__(
            instructions=build_instructions(controller), tools=build_tools(controller)
        )
        self.controller = controller
        self._console = console
        self._seen: set[str] = set()

    async def refresh(self) -> None:
        """Apply a new identity or language to the prompt and the tool list."""
        await self.update_instructions(build_instructions(self.controller))
        await self.update_tools(build_tools(self.controller))

    def gate(self, message: llm.ChatMessage) -> bool:
        """True when the model may answer. Also scrubs digit codes from the message."""
        if message.id in self._seen:
            return True
        self._seen.add(message.id)
        text = message.text_content or ""
        typed = text.strip().replace(" ", "")
        # The laptop console has no keypad, so a typed six-digit line stands in for it.
        if self._console and len(typed) == 6 and typed.isdigit() and not self.controller.verified:
            message.content = ["[code removed]"]
            self.controller.spawn(self.controller.submit_code(typed))
            return False
        allowed = self.controller.handle_utterance(text)
        if allowed is None:
            message.content = [redact_codes(text)[0]]
            return False
        if allowed != text:
            message.content = [allowed]
        return True

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        if not self.gate(new_message):
            raise StopResponse()

    async def llm_node(self, chat_ctx, tools, model_settings) -> AsyncIterable:
        # Typed console turns skip on_user_turn_completed, so gate here as well.
        last = chat_ctx.items[-1] if chat_ctx.items else None
        if isinstance(last, llm.ChatMessage) and last.role == "user" and not self.gate(last):
            return
        context = chat_ctx.copy()
        context.truncate(max_items=_HISTORY_ITEMS)
        if self.controller.uncertain:
            context.add_message(role="system", content=_UNCERTAIN)
        elif self.controller.unconfirmed:
            context.add_message(role="system", content=_UNCONFIRMED)
        try:
            async for chunk in Agent.default.llm_node(self, context, tools, model_settings):
                yield chunk
        except Exception as exc:  # any provider failure: never leave the caller in silence
            logger.warning("Model unavailable error=%s", type(exc).__name__)
            yield self.controller.phrase("llm_down")
