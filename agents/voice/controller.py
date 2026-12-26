"""One phone call: verification, language, tool actions and confirmation gating.

No LiveKit imports here. The agent supplies `say`, and calls `handle_utterance`
and `handle_dtmf`. Writes happen only from those two, after a spoken read-back,
so the model can propose a change but can never execute one.
"""

import asyncio
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import httpx
from pydantic import ValidationError

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.tools import catalogue, leads, learner, lessons
from shared.workflows.confirmation import ConfirmationError, PendingConfirmation
from shared.workflows.graph import LessonProposal, WorkflowError, WorkflowReply
from shared.workflows.state import ConversationState
from voice.language import (
    LANGUAGES,
    PHRASES,
    VARIANTS,
    confirmation_reply,
    redact_codes,
    rupees,
    spoken_when,
)
from voice.session import VoiceSessionManager

logger = logging.getLogger(__name__)

MAX_CODE_ATTEMPTS = 3
CODE_LENGTH = 6
_REASON_LIMIT = 250  # the API refuses longer callback reasons
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_TEST_REFUSAL = "Only the office can change a driving test. Offer a call back."


@dataclass
class Proposal:
    """The read-back the caller must hear in full before a yes counts."""

    text: str
    handle: Any
    cancelling: bool = False

    def heard(self) -> bool:
        if self.handle is None:
            return True
        return self.handle.done() and not self.handle.interrupted


class CallController:
    def __init__(
        self,
        client: ThirdGearClient,
        *,
        room_name: str,
        say: Callable[[str], Any],
        language: str = "hi",
        caller_number: str | None = None,
        on_identity_change: Callable[[], Any] | None = None,
        on_language_change: Callable[[str], Any] | None = None,
        on_end_call: Callable[[], Any] | None = None,
    ) -> None:
        self.client = client
        self.session = VoiceSessionManager(room_id=room_name)
        self.workflow = self.session.workflow
        self.identity = self.session.identity
        self.language = language
        self._say = say
        self._said: dict[tuple[str, str], int] = {}
        self.facts = ""
        self._on_identity_change = on_identity_change
        self._on_language_change = on_language_change
        self._on_end_call = on_end_call
        self.set_caller(caller_number)
        self.awaiting_code = False
        self.ended = False
        self.executing = False
        self.code_attempts = 0
        self.proposal: Proposal | None = None
        # Set when an offer was dropped without a yes, until the next read-back.
        self.unconfirmed = False
        # Action hash -> (action, details) of office requests whose outcome is unknown.
        self._unresolved: dict[str, tuple[str, dict[str, Any]]] = {}
        self.tasks: set[asyncio.Task] = set()
        self._courses: dict[str, Any] = {}
        self._enrollments: dict[str, Any] = {}
        self._lessons: dict[str, Any] = {}
        # slot ref -> (slot_id, booking being moved or None, enrollment or None)
        self._slots: dict[str, tuple[str, UUID | None, UUID | None]] = {}
        self._slot_count = 0

    # -- basics ---------------------------------------------------------------

    @property
    def verified(self) -> bool:
        return self.identity.state.verified

    @property
    def uncertain(self) -> bool:
        """True while a write was sent but its outcome is still unknown."""
        return bool(self.workflow.get_state(self.session.room_id).unresolved_keys)

    def _pending_unresolved(self) -> bool:
        state = self.workflow.get_state(self.session.room_id)
        pending = state.pending_confirmation
        return pending is not None and pending.action_hash in state.unresolved_keys

    def _original(self, action: str, arguments: dict[str, Any], *same: str) -> dict[str, Any]:
        """Details of an unresolved request matching on `same`, else the new ones.

        The model rarely repeats itself word for word, and only identical details can
        share the first key. Anything else would save the request a second time.
        """
        keys = self.workflow.get_state(self.session.room_id).unresolved_keys
        for action_hash, (sent_action, sent) in self._unresolved.items():
            if (
                action_hash in keys
                and sent_action == action
                and all(sent[f].casefold() == arguments[f].casefold() for f in same)
            ):
                return dict(sent)
        return arguments

    def set_caller(self, number: str | None) -> None:
        """Record the SIP number. It is a contact and rate-limit key, never an identity."""
        try:
            leads.normalize_phone(number or "")
        except leads.InvalidPhoneError:
            number = None  # withheld, or a label such as "anonymous"
        self.caller_number = number
        self.identity.set_phone(number or f"call-{self.session.room_id}-{uuid4().hex[:8]}")

    def context(self, intent_id: str | None = None) -> RequestContext:
        return self.identity.to_context(intent_id=intent_id or uuid4().hex)

    def phrase(self, key: str, **values: str) -> str:
        options = (PHRASES[self.language][key], *VARIANTS.get(self.language, {}).get(key, ()))
        used = self._said.get((self.language, key), 0)
        self._said[(self.language, key)] = used + 1
        return options[used % len(options)].format(**values)

    async def load_facts(self) -> None:
        """Fetch courses and school details up front, so common questions need no tool call."""
        try:
            school, courses = await self.school_info(), await self.list_courses()
        except (ApiClientError, httpx.HTTPError, ValidationError) as exc:
            logger.warning("School facts unavailable error=%s", type(exc).__name__)
            return
        self.facts = f"School: {school}\nCourses: {courses}"

    def say(self, text: str) -> Any:
        if self.ended:
            return None
        try:
            return self._say(text)
        except RuntimeError:  # the session closed underneath us
            return None

    def speak(self, key: str, **values: str) -> Any:
        return self.say(self.phrase(key, **values))

    def spawn(self, coro) -> None:
        """Run outside the speech turn, so barge-in cannot cancel a write half way."""
        task = asyncio.ensure_future(coro)
        self.tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and task.exception():
            logger.error("Call task failed error=%s", type(task.exception()).__name__)

    async def drain(self) -> None:
        while self.tasks:
            await asyncio.wait(set(self.tasks))

    def set_language(self, language: str) -> str:
        code = language.strip().lower()
        code = {name.lower(): key for key, name in LANGUAGES.items()}.get(code, code)
        if code not in LANGUAGES:
            return "Only Hinglish, Hindi, Marathi and English are supported."
        self.language = code
        if self._on_language_change:
            self._on_language_change(code)
        return f"Language is now {LANGUAGES[code]}. Reply only in {LANGUAGES[code]} from now on."

    def end_call(self) -> None:
        """Say goodbye and drop the line. The model may ask; code does the hang-up."""
        if self._on_end_call:
            self._on_end_call()

    async def hangup(self) -> None:
        """Forget identity and any unconfirmed action. A write already sent is allowed to end."""
        if self.ended:
            return
        self.ended = True
        self.proposal = None
        if self.tasks:
            await asyncio.wait(set(self.tasks), timeout=8)
        self.session.on_hangup()
        for store in (
            self._courses, self._enrollments, self._lessons, self._slots, self._unresolved
        ):
            store.clear()
        self.awaiting_code = False
        self.caller_number = None

    async def _identity_changed(self) -> None:
        if self._on_identity_change:
            result = self._on_identity_change()
            if asyncio.iscoroutine(result):
                await result

    async def refresh_session(self) -> bool:
        """Re-open the 15-minute token with the code already keyed in on this call."""
        code = self.identity.state.code
        if not code or self.ended:
            return False
        try:
            return await self.identity.verify(self.client, code=code)
        except (httpx.HTTPError, ValidationError):
            return False

    async def expire_identity(self, exc: ApiClientError) -> None:
        self.session.handle_api_error(exc)
        self.identity.state.actor_id = None
        self.identity.state.code = None
        self.workflow.reset_conversation(self.session.room_id)
        self.proposal = None
        self._enrollments.clear()
        self._lessons.clear()
        self._slots.clear()
        self.awaiting_code = True
        await self._identity_changed()
        self.speak("expired")

    # -- verification ---------------------------------------------------------

    def start_verification(self) -> None:
        if self.verified:
            return
        # A code starting with 1 or 2 must never answer an earlier read-back.
        self.workflow.discard_pending(self.session.room_id)
        self.proposal = None
        self.awaiting_code = True
        self.identity.state.dtmf_buffer = ""
        self.speak("enter_code" if self.code_attempts < MAX_CODE_ATTEMPTS else "locked")

    async def submit_code(self, code: str) -> bool:
        """Verify a keypad code. The code is never logged or given to the model."""
        if self.verified or self.ended:
            return self.verified
        if len(code) != CODE_LENGTH:
            self.speak("enter_code")
            return False
        if self.code_attempts >= MAX_CODE_ATTEMPTS:
            self.speak("locked")
            return False
        try:
            ok = await self.identity.verify(self.client, code=code)
        except (httpx.HTTPError, ValidationError) as exc:
            logger.warning("Verification unavailable error=%s", type(exc).__name__)
            self.speak("verify_down")
            return False
        if not ok:
            error = self.identity.error_code
            logger.info("Verification failed code=%s", error)
            if error == "INVALID_CODE":
                self.code_attempts += 1
                self.speak("bad_code" if self.code_attempts < MAX_CODE_ATTEMPTS else "locked")
            elif error == "RATE_LIMITED":
                self.code_attempts = MAX_CODE_ATTEMPTS
                self.speak("locked")
            else:  # SERVICE_AUTH and the like are our fault, not the caller's
                self.speak("verify_down")
            return False
        self.awaiting_code = False
        # A verified identity starts clean: nothing proposed before it can be confirmed.
        self.proposal = None
        self.workflow.reset_conversation(self.session.room_id)
        await self._identity_changed()
        self.speak("verified")
        return True

    def handle_dtmf(self, digit: str) -> None:
        """Keypad input: a code, 1/2 to answer a read-back, or 0 for a call back."""
        if self.ended:
            return
        pending = self.workflow.get_state(self.session.room_id).pending_confirmation
        if not self.identity.state.dtmf_buffer:
            if pending and self.proposal and digit in ("1", "2"):
                self._answer("yes" if digit == "1" else "no")
                return
            if digit == "0":
                self._callback_by_keypad()
                return
        if self.verified:
            return
        self.awaiting_code = True
        code = self.identity.push_dtmf_digit(digit)
        if code:
            self.spawn(self.submit_code(code))

    def _callback_by_keypad(self) -> None:
        if self.executing:
            self.speak("one_moment")
        elif self.caller_number:
            self.request_callback("Caller pressed 0 and asked the office to call back.")
        else:
            self.speak("need_number")

    # -- confirmation gate ----------------------------------------------------

    def handle_utterance(self, text: str) -> str | None:
        """Gate one finished caller turn.

        Returns None when code has dealt with it (the model must not answer), else the
        text the model may see.
        """
        clean, had_code = redact_codes(text)
        if had_code and not self.verified and (self.awaiting_code or clean == "[code removed]"):
            self.awaiting_code = True
            self.speak("code_by_keypad")
            return None

        pending = self.workflow.get_state(self.session.room_id).pending_confirmation
        if pending is None or self.proposal is None:
            return clean
        if self.executing:
            self.speak("one_moment")
            return None
        answer = confirmation_reply(clean, cancelling=self.proposal.cancelling)
        if answer == "other":
            # A correction or a question: the old offer is dead and must be proposed again.
            self.unconfirmed = not self._pending_unresolved()
            self.workflow.discard_pending(self.session.room_id)
            self.proposal = None
            return clean
        self._answer(answer)
        return None

    def _answer(self, answer: str) -> None:
        if self.executing:
            self.speak("one_moment")
        elif answer == "no":
            # After a lost reply, "nothing was changed" could be false.
            key = "left_unknown" if self._pending_unresolved() else "declined"
            self.workflow.discard_pending(self.session.room_id)
            self.proposal = None
            self.speak(key)
        elif not self.proposal.heard():
            # They answered over the read-back, so they have not heard all of it.
            self.proposal.handle = self.say(self.proposal.text)
        else:
            self.executing = True
            self.spawn(self._execute())

    async def _execute(self, *, renewed: bool = False) -> None:
        state = self.workflow.get_state(self.session.room_id)
        pending = state.pending_confirmation
        arguments = dict(state.arguments)
        try:
            if self.ended or pending is None:
                return
            if pending.action in ("create_enquiry", "request_callback"):
                await self._execute_office(pending, dict(arguments))
            else:
                reply = await self.workflow.confirm_and_execute(
                    self.client,
                    self.context(pending.idempotency_key),
                    token=pending.token,
                )
                self._report(reply)
            state.unresolved_keys.pop(pending.action_hash, None)
            self.proposal = None
        except ConfirmationError:
            self.workflow.discard_pending(self.session.room_id)
            self.proposal = None
            self.speak("too_late")
        except ApiClientError as exc:
            logger.warning("Write failed status=%d code=%s", exc.status_code, exc.code)
            if exc.status_code == 401 and self.verified:
                if not renewed and await self.refresh_session():
                    await self._execute(renewed=True)  # same pending, same key
                else:
                    await self.expire_identity(exc)
            elif exc.status_code >= 500:
                self._uncertain(state, pending, arguments)
            else:
                state.unresolved_keys.pop(pending.action_hash, None)
                self.workflow.discard_pending(self.session.room_id)
                self.proposal = None
                self.speak("failed")
        except (httpx.HTTPError, ValidationError) as exc:
            logger.warning("Write outcome unknown error=%s", type(exc).__name__)
            self._uncertain(state, pending, arguments)
        finally:
            self.executing = False

    def _uncertain(
        self, state: ConversationState, pending: PendingConfirmation, arguments: dict[str, Any]
    ) -> None:
        """Keep the key: a retry, or the same change proposed again, must reuse it."""
        state.unresolved_keys[pending.action_hash] = pending.idempotency_key
        if pending.action in ("create_enquiry", "request_callback"):
            self._unresolved[pending.action_hash] = (pending.action, arguments)
        if self.proposal:
            self.proposal.handle = self.speak("uncertain")

    async def _execute_office(self, pending, args: dict[str, Any]) -> None:
        pending.validate_for(
            actor_id=self.identity.state.actor_id,
            action=pending.action,
            arguments=args,
            token=pending.token,
        )
        context = self.context(pending.idempotency_key)
        if pending.action == "create_enquiry":
            course_id = UUID(args.pop("course_id"))
            await leads.create_enquiry(
                self.client, context, course_id=course_id, consent_given=True, **args
            )
            done = "enquiry_done"
        else:
            await leads.request_assistance(self.client, context, consent_given=True, **args)
            done = "callback_done"
        self.workflow.discard_pending(self.session.room_id)
        self.speak(done)

    def _report(self, reply: WorkflowReply) -> None:
        result = reply.booking_result
        if result is None:
            self.speak("failed")
            return
        if result.outcome in ("booked", "rescheduled", "cancelled") and result.booking:
            key = result.outcome
            if key == "cancelled" and result.booking.status == "late_cancelled":
                key = "late_cancelled"
            self._slots.clear()
            self._lessons.clear()
            self.speak(key, when=spoken_when(result.booking.starts_at, self.language))
        elif result.outcome == "conflict":
            self._slots.clear()
            self.speak("conflict")
        else:
            self.speak("no_credits" if result.error_code == "NO_CREDITS" else "rejected")

    def _read_back(self, details: str, *, cancelling: bool = False) -> None:
        self.awaiting_code = self.unconfirmed = False
        text = f"{details} {self.phrase('ask_confirm')}"
        self.proposal = Proposal(text=text, handle=self.say(text), cancelling=cancelling)

    # -- guarded tool runner --------------------------------------------------

    async def run_tool(self, tool: str, /, **arguments: Any) -> str | None:
        """Call one action. None means code already spoke, so the model stays quiet."""
        action = getattr(self, tool)
        for attempt in (1, 2):
            if self.executing and tool in _PROPOSALS:
                return "A change is still being saved. Ask the caller to wait a moment."
            try:
                result = action(**arguments)
                if asyncio.iscoroutine(result):
                    result = await result
                return result
            except learner.UnverifiedCallerError:
                self.start_verification()
                return None
            except (WorkflowError, leads.InvalidPhoneError) as exc:
                return str(exc)
            except ApiClientError as exc:
                logger.warning(
                    "Tool %s failed status=%d code=%s", tool, exc.status_code, exc.code
                )
                if exc.status_code == 401 and self.verified:
                    if attempt == 1 and await self.refresh_session():
                        continue
                    await self.expire_identity(exc)
                    return None
                return f"The system refused: {exc.message}"
            except (httpx.HTTPError, ValidationError) as exc:
                logger.warning("Tool %s unavailable error=%s", tool, type(exc).__name__)
                return "The school system is not responding. Apologise and offer a call back."
            except (ValueError, KeyError) as exc:
                logger.info("Tool %s bad input error=%s", tool, type(exc).__name__)
                return "That input was not valid. Ask the caller again."
        return None

    # -- public actions -------------------------------------------------------

    async def school_info(self) -> str:
        return (await catalogue.school_info(self.client)).model_dump_json(exclude_none=True)

    async def list_courses(self) -> str:
        found = await catalogue.list_courses(self.client)
        self._courses = {f"C{n}": c for n, c in enumerate(found.items, 1)}
        return _json(
            [
                {
                    "ref": ref,
                    "name": c.name,
                    "fee": rupees(c.fee_paise),
                    "priced": "per lesson" if c.pricing_unit == "lesson" else "whole course",
                    "road_lessons": c.included_road_lessons or c.lessons,
                    "minutes_each": c.lesson_minutes,
                    "vehicle": c.vehicle_class,
                    "about": c.description,
                }
                for ref, c in self._courses.items()
            ]
        )

    def create_enquiry(
        self,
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
        course = self._courses.get(course_ref.strip().upper())
        if course is None:
            return "Call list_courses first and use one of its refs."
        if not name.strip() or any(c in name for c in "[]<>{}_"):
            return "Ask for the caller's name."
        if course.name == "Refresher" and not has_driving_licence:
            return (
                "Refresher is only for people who already hold a driving licence. Ask whether "
                "they do; if not, suggest another course."
            )
        own = not phone.strip()
        if own and not self.caller_number:
            return "Ask for a 10-digit Indian mobile number to call back on."
        number = leads.normalize_phone(self.caller_number if own else phone)
        if not number.startswith("+91"):
            return "The office can only record Indian numbers. Ask for a 10-digit Indian mobile."
        arguments = {
            "name": name.strip(),
            "phone": number,
            "course_id": str(course.id),
            "has_learner_licence": has_learner_licence,
            "licence_holder": bool(has_driving_licence),
            "preferred_time": preferred_time,
            "pickup_area": pickup_area,
            "trial_requested": trial_requested,
            "woman_instructor": woman_instructor,
            "notes": notes,
        }
        original = self._original("create_enquiry", arguments, "phone", "course_id", "name")
        # Notes are never read out, so a change there needs no explanation.
        changed = {**original, "notes": ""} != {**arguments, "notes": ""}
        arguments = original
        self.workflow.propose_action(
            self.context(), action="create_enquiry", arguments=arguments, summary="Enquiry."
        )
        summary = self._enquiry_summary(course.name, own, arguments)
        self._read_back(f"{self.phrase('retry_first')} {summary}" if changed else summary)
        return None

    def _contact(self, number: str, own: bool) -> str:
        if own:
            last = " ".join(number[-4:])
            return {
                "mix": f"आपका यही number, last में {last}",
                "hi": f"जिस नंबर से आप कॉल कर रहे हैं, आखिर में {last}",
                "mr": f"तुम्ही ज्या नंबरवरून कॉल करत आहात, शेवटी {last}",
                "en": f"the number you are calling from, ending {last}",
            }[self.language]
        return " ".join(number.removeprefix("+91"))

    def _enquiry_summary(self, course: str, own: bool, a: dict[str, Any]) -> str:
        contact = self._contact(a["phone"], own)
        lang = self.language
        extras = [a["pickup_area"].strip(), a["preferred_time"].strip()]
        if a["trial_requested"]:
            trial = {"mix": "trial lesson", "hi": "ट्रायल लेसन", "mr": "ट्रायल लेसन", "en": "a trial lesson"}
            extras.append(trial[lang])
        if a["woman_instructor"]:
            woman = {
                "mix": "lady instructor",
                "hi": "महिला प्रशिक्षक",
                "mr": "महिला प्रशिक्षक",
                "en": "a woman instructor",
            }
            extras.append(woman[lang])
        if a["licence_holder"]:
            holds = {
                "mix": "driving licence है",
                "hi": "ड्राइविंग लाइसेंस है",
                "mr": "ड्रायव्हिंग लायसन्स आहे",
                "en": "has a driving licence",
            }
            extras.append(holds[lang])
        elif a["has_learner_licence"] is not None:
            yes = a["has_learner_licence"]
            extras.append(
                {
                    "mix": f"learner licence {'है' if yes else 'नहीं है'}",
                    "hi": f"लर्नर लाइसेंस {'है' if yes else 'नहीं है'}",
                    "mr": f"लर्नर लायसन्स {'आहे' if yes else 'नाही'}",
                    "en": f"{'has a' if yes else 'no'} learner's licence",
                }[lang]
            )
        more = ", ".join(x for x in extras if x)
        more = f", {more}" if more else ""
        return {
            "mix": (
                f"तो मैं note कर रही हूँ: {a['name']}, {course} course, {contact}{more}। "
                "Office ये details रखेगा और आपको call करेगा।"
            ),
            "hi": (
                f"मैं यह पूछताछ दर्ज करूँगी: नाम {a['name']}, कोर्स {course}, फ़ोन {contact}{more}। "
                "आपकी सहमति से ऑफ़िस ये जानकारी रखेगा और आपको कॉल करेगा।"
            ),
            "mr": (
                f"मी ही चौकशी नोंदवणार: नाव {a['name']}, कोर्स {course}, फोन {contact}{more}. "
                "तुमच्या संमतीने ऑफिस ही माहिती ठेवेल आणि तुम्हाला कॉल करेल."
            ),
            "en": (
                f"I will record this enquiry: name {a['name']}, course {course}, "
                f"phone {contact}{more}. With your consent the office will keep these details "
                "and call you."
            ),
        }[lang]

    def request_callback(self, reason: str, phone: str = "") -> str | None:
        own = not phone.strip()
        if own and not self.caller_number:
            return "Ask for a mobile number to call back on."
        number = leads.normalize_phone(self.caller_number if own else phone)
        arguments = {"contact": number, "reason": reason.strip()[:_REASON_LIMIT] or "Call back"}
        self.workflow.propose_action(
            self.context(),
            action="request_callback",
            arguments=self._original("request_callback", arguments, "contact"),
            summary="Callback.",
        )
        contact = self._contact(number, own)
        self._read_back(
            {
                "mix": f"मैं office को बोल देती हूँ कि {contact} पर call back करें।",
                "hi": f"मैं ऑफ़िस से {contact} पर कॉल-बैक की अर्ज़ी दर्ज करूँगी।",
                "mr": f"मी ऑफिसकडून {contact} वर कॉल-बॅकची विनंती नोंदवणार.",
                "en": f"I will ask the office to call you back on {contact}.",
            }[self.language]
        )
        return None

    # -- private actions (verified learner only) ------------------------------

    async def my_account(self) -> str:
        context = self.context()
        profile = await learner.my_profile(self.client, context)
        enrolled = await learner.my_courses(self.client, context)
        self._enrollments = {f"E{n}": e for n, e in enumerate(enrolled.items, 1)}
        return _json(
            {
                "name": profile.name,
                "courses": [
                    {"ref": ref, "course": e.course, **e.credit_summary.model_dump()}
                    for ref, e in self._enrollments.items()
                ],
            }
        )

    async def my_lessons(self) -> str:
        found = await lessons.upcoming_lessons(self.client, self.context())
        self._lessons = {f"L{n}": b for n, b in enumerate(found[:8], 1)}
        if not self._lessons:
            return "There are no upcoming lessons."
        return _json(
            [
                {
                    "ref": ref,
                    "when": spoken_when(b.starts_at, self.language),
                    "kind": "driving test" if b.kind == "test" else b.kind,
                    "status": b.status,
                    "instructor": b.instructor_name,
                    "vehicle": b.vehicle_label,
                    "pickup": b.pickup_requested,
                    "lessons_lost_if_cancelled_now": b.cancellation_credit_cost,
                }
                for ref, b in self._lessons.items()
            ]
        )

    def _offer(self, slots, booking: UUID | None, enrollment: UUID | None) -> str:
        self.proposal = None
        self._slots.clear()
        offered = []
        for slot in slots[:6]:
            self._slot_count += 1  # refs are never reused within a call
            ref = f"S{self._slot_count}"
            self._slots[ref] = (slot.slot_id, booking, enrollment)
            offered.append(
                {
                    "ref": ref,
                    "when": spoken_when(slot.starts_at, self.language),
                    "instructor": slot.instructor_name,
                    "vehicle": slot.vehicle_label,
                }
            )
        if not offered:
            return "No free times in that window. Suggest another day or time."
        return _json({"free": offered, "note": "Say two or three of these, not all."})

    async def find_slots(
        self,
        date_iso: str,
        from_time: str = "06:00",
        to_time: str = "20:00",
        course_ref: str = "",
        woman_instructor: bool = False,
    ) -> str:
        context = self.context()
        learner._require_verified(context)
        date.fromisoformat(date_iso)
        if not (_TIME.fullmatch(from_time) and _TIME.fullmatch(to_time)):
            raise ValueError("time")
        if not self._enrollments:
            await self.my_account()
        chosen = self._enrollments.get(course_ref.strip().upper())
        if chosen is None:
            if len(self._enrollments) != 1:
                return "Ask which course. Call my_account and pass its ref as course_ref."
            chosen = next(iter(self._enrollments.values()))
        reply = await self.workflow.offer_slots(
            self.client,
            context,
            enrollment_id=chosen.id,
            date=date_iso,
            from_time=from_time,
            to_time=to_time,
            preference="female" if woman_instructor else None,
        )
        return self._offer(reply.slots, None, chosen.id)

    async def find_move_slots(self, lesson_ref: str, date_iso: str) -> str:
        context = self.context()
        learner._require_verified(context)
        date.fromisoformat(date_iso)
        booking = self._lessons.get(lesson_ref.strip().upper())
        if booking is None:
            return "Call my_lessons first and use one of its refs."
        if booking.kind == "test":
            return _TEST_REFUSAL
        reply = await self.workflow.offer_replacement_slots(
            self.client, context, booking_id=booking.id, date=date_iso
        )
        return self._offer(reply.slots, booking.id, None)

    async def book_slot(self, slot_ref: str, pickup_requested: bool = False) -> str | None:
        context = self.context()
        learner._require_verified(context)
        offered = self._slots.get(slot_ref.strip().upper())
        if offered is None or offered[2] is None:
            return "That time is not on offer. Call find_slots again."
        reply = await self.workflow.propose_booking(
            self.client,
            context,
            enrollment_id=offered[2],
            slot_id=offered[0],
            pickup_requested=pickup_requested,
        )
        self._read_back(self._lesson_summary(reply.proposal))
        return None

    async def move_lesson(self, lesson_ref: str, slot_ref: str) -> str | None:
        context = self.context()
        learner._require_verified(context)
        booking = self._lessons.get(lesson_ref.strip().upper())
        offered = self._slots.get(slot_ref.strip().upper())
        if booking is None or offered is None or offered[1] != booking.id:
            return "Call my_lessons, then find_move_slots for that lesson, then try again."
        reply = await self.workflow.propose_move(
            self.client, context, booking_id=booking.id, slot_id=offered[0]
        )
        self._read_back(self._lesson_summary(reply.proposal))
        return None

    async def cancel_lesson(self, lesson_ref: str) -> str | None:
        context = self.context()
        learner._require_verified(context)
        booking = self._lessons.get(lesson_ref.strip().upper())
        if booking is None:
            return "Call my_lessons first and use one of its refs."
        if booking.kind == "test":
            return _TEST_REFUSAL
        reply = await self.workflow.propose_cancel(self.client, context, booking_id=booking.id)
        self._read_back(self._lesson_summary(reply.proposal), cancelling=True)
        return None

    def _lesson_summary(self, p: LessonProposal) -> str:
        lang = self.language
        when = spoken_when(p.starts_at, lang)
        who = ", ".join(x for x in (p.instructor_name, p.vehicle_label) if x)
        if p.action == "book_lesson":
            pickup = {
                "mix": ("घर से pick-up के साथ", "pick-up के बिना"),
                "hi": ("घर से पिक-अप के साथ", "बिना पिक-अप"),
                "mr": ("घरून पिक-अपसह", "पिक-अपशिवाय"),
                "en": ("with home pick-up", "without pick-up"),
            }[lang][0 if p.pickup_requested else 1]
            return {
                "mix": f"तो नया lesson {when}, {who}, {pickup}। इसमें आपका 1 lesson use होगा।",
                "hi": f"नई लेसन {when}, {who}, {pickup}। इसमें आपकी 1 लेसन लगेगी।",
                "mr": f"नवीन लेसन {when}, {who}, {pickup}. यात तुमची 1 लेसन वापरली जाईल.",
                "en": f"New lesson on {when}, {who}, {pickup}. It uses 1 lesson.",
            }[lang]
        if p.action == "move_lesson":
            old = spoken_when(p.previous_starts_at, lang)
            return {
                "mix": f"आपका {old} वाला lesson shift होकर {when} होगा, {who}। कोई lesson नहीं कटेगा।",
                "hi": f"आपकी {old} वाली लेसन बदलकर {when} होगी, {who}। कोई लेसन नहीं कटेगी।",
                "mr": f"तुमची {old} ची लेसन बदलून {when} होईल, {who}. लेसन कापली जाणार नाही.",
                "en": f"Your lesson moves from {old} to {when}, {who}. No lesson is lost.",
            }[lang]
        cost = p.credit_cost
        return {
            "mix": f"{when} वाला lesson cancel होगा। "
            + (
                f"तीन घंटे से कम बचे हैं, तो आपका {cost} lesson कट जाएगा।"
                if cost
                else "आपका कोई lesson नहीं कटेगा।"
            ),
            "hi": f"{when} की लेसन रद्द होगी। "
            + (
                f"तीन घंटे से कम बचे हैं, इसलिए आपकी {cost} लेसन कट जाएगी।"
                if cost
                else "आपकी कोई लेसन नहीं कटेगी।"
            ),
            "mr": f"{when} ची लेसन रद्द होईल. "
            + (
                f"तीन तासांपेक्षा कमी वेळ आहे, म्हणून तुमची {cost} लेसन कापली जाईल."
                if cost
                else "तुमची कोणतीही लेसन कापली जाणार नाही."
            ),
            "en": f"This cancels your lesson on {when}. "
            + (
                f"It is less than three hours away, so you lose {cost} lesson."
                if cost
                else "You do not lose a lesson."
            ),
        }[lang]

    async def my_progress(self) -> str:
        summary = await learner.progress(self.client, self.context())
        return summary.model_dump_json(exclude_none=True)

    async def my_balance(self) -> str:
        bill = await learner.get_balance(self.client, self.context())
        return _json(
            {
                "charged": rupees(bill.charged_paise),
                "paid": rupees(bill.paid_paise),
                "due": rupees(bill.due_paise),
                "charges": [
                    {"for": c.data.description, "amount": rupees(c.data.amount_paise)}
                    for c in bill.charges[:5]
                ],
            }
        )

    async def my_licence(self) -> str:
        status = await learner.licence_status(self.client, self.context())
        if not status.items:
            return "No licence record yet."
        return status.items[0].data.model_dump_json(exclude_none=True)

    async def my_documents(self) -> str:
        missing = await learner.pending_documents(self.client, self.context())
        return _json({"still_needed": missing}) if missing else "All documents are checked."


# Tools that replace the pending action, so they must wait for a write in flight.
_PROPOSALS = frozenset(
    "create_enquiry request_callback find_slots find_move_slots "
    "book_slot move_lesson cancel_lesson".split()
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
