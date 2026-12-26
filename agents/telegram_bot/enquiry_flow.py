"""New enquiry and office callback, collected step by step with explicit consent."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

import httpx

from shared.channels.events import Reply
from shared.client.errors import ApiClientError
from shared.tools.catalogue import format_inr, list_courses
from shared.tools.leads import (
    InvalidPhoneError,
    create_enquiry,
    normalize_phone,
    request_assistance,
)
from shared.tools.lessons import IST
from telegram_bot.turn import GUEST_MENU_CHOICES, Turn

CALLBACK_REASON = "Callback requested on Telegram"


def _stop(turn: Turn) -> tuple[str, str]:
    return turn.button("Stop", "abort")


def _ask(turn: Turn, step: str, text: str, choices: list[tuple[str, str]] | None = None) -> Reply:
    assert turn.chat.flow is not None
    turn.chat.flow["step"] = step
    return Reply(text=text, choices=[*(choices or []), _stop(turn)])


def _option(turn: Turn, label: str, step: str, value: Any) -> tuple[str, str]:
    return turn.button(label, "enquiry", step=step, value=value)


async def start_enquiry(turn: Turn) -> Reply:
    courses = (await list_courses(turn.client)).items
    turn.chat.flow = {"step": "course", "answers": {}}
    return _ask(
        turn,
        "course",
        "Which vehicle and course would you like to learn?",
        [
            _option(
                turn,
                f"{c.name} ({c.vehicle_class or 'course'}) {format_inr(c.fee_paise)}",
                "course",
                {"id": str(c.id), "name": c.name},
            )
            for c in courses
        ],
    )


def _ask_licence(turn: Turn) -> Reply:
    return _ask(
        turn,
        "licence",
        "Do you already have a licence?",
        [
            _option(turn, "No licence yet", "licence", "none"),
            _option(turn, "Learner's licence", "licence", "learner"),
            _option(turn, "Driving licence", "licence", "driving"),
        ],
    )


def _ask_trial(turn: Turn) -> Reply:
    return _ask(
        turn,
        "trial",
        "Would you like a trial lesson first?",
        [
            _option(turn, "Yes, a trial", "trial", True),
            _option(turn, "No", "trial", False),
        ],
    )


def _ask_pickup(turn: Turn) -> Reply:
    return _ask(
        turn,
        "pickup",
        "Where should we pick you up? Type the address or area.",
        [_option(turn, "No pick-up needed", "pickup", "")],
    )


def _ask_time(turn: Turn) -> Reply:
    return _ask(
        turn,
        "time",
        "When would you like your lessons? For example: weekdays 7 AM.",
        [_option(turn, "Any time", "time", "")],
    )


def _ask_instructor(turn: Turn) -> Reply:
    return _ask(
        turn,
        "instructor",
        "Any preference for your instructor?",
        [
            _option(turn, "No preference", "instructor", False),
            _option(turn, "Woman instructor", "instructor", True),
        ],
    )


def _ask_consent(turn: Turn) -> Reply:
    assert turn.chat.flow is not None
    answers = turn.chat.flow["answers"]
    licence = {"none": "none", "learner": "learner's licence", "driving": "driving licence"}
    lines = [
        "Please check your details:",
        f"• Name: {answers['name']}",
        f"• Phone: {answers['phone']}",
        f"• Course: {answers['course']['name']}",
        f"• Licence: {licence[answers['licence']]}",
        f"• Trial lesson: {'yes' if answers['trial'] else 'no'}",
        f"• Pick-up: {answers['pickup'] or 'not needed'}",
        f"• Preferred time: {answers['time'] or 'any'}",
        f"• Woman instructor: {'yes' if answers['instructor'] else 'no preference'}",
        "",
        "May we save these details and contact you about your enquiry?",
    ]
    # Fixed here so that pressing the button again retries the same write.
    turn.chat.flow.setdefault("intent_id", f"tg-enq-{turn.event.event_id}")
    return _ask(turn, "consent", "\n".join(lines), [_option(turn, "Yes, send", "consent", True)])


async def _submit(turn: Turn) -> Reply:
    flow = turn.chat.flow
    assert flow is not None
    answers = flow["answers"]
    issued = answers.get("issued")
    try:
        await create_enquiry(
            turn.client,
            turn.guest_context(flow["intent_id"]),
            name=answers["name"],
            phone=answers["phone"],
            course_id=UUID(answers["course"]["id"]),
            consent_given=True,
            pickup_area=answers["pickup"],
            preferred_time=answers["time"],
            trial_requested=answers["trial"],
            has_learner_licence=answers["licence"] == "learner",
            learner_licence_issued_on=date.fromisoformat(issued) if issued else None,
            licence_holder=answers["licence"] == "driving",
            woman_instructor=answers["instructor"],
        )
    except (ApiClientError, httpx.HTTPError) as exc:
        if isinstance(exc, ApiClientError) and exc.status_code < 500:
            turn.sessions.reset(turn.event.conversation_id)
            return Reply(text=f"{exc.message} Please start again.", choices=GUEST_MENU_CHOICES)
        return _ask(
            turn,
            "consent",
            "I could not confirm that your enquiry was saved. Press the button to try again.",
            [_option(turn, "Try again", "consent", True)],
        )
    turn.sessions.reset(turn.event.conversation_id)
    trial = " They will arrange your trial lesson." if answers["trial"] else ""
    return Reply(
        text=f"Thank you, your enquiry is saved. Our office will contact you.{trial}",
        choices=GUEST_MENU_CHOICES,
    )


async def on_option(turn: Turn, data: dict[str, Any]) -> Reply:
    flow = turn.chat.flow
    step, value = data["step"], data["value"]
    if flow is None or flow.get("step") != step:
        return Reply(text="That button has expired. Please start again.", choices=GUEST_MENU_CHOICES)
    answers = flow["answers"]
    if step == "consent":
        return await _submit(turn)
    answers[step] = value
    if step == "course":
        return _ask(turn, "name", "What is the learner's full name?")
    if step == "licence":
        if answers["course"]["name"] == "Refresher" and value != "driving":
            return _ask(
                turn,
                "licence",
                "Refresher is for people who hold a driving licence. Choose your licence, "
                "or press Stop and pick another course.",
                [_option(turn, "Driving licence", "licence", "driving")],
            )
        if value == "learner":
            return _ask(
                turn,
                "issued",
                "When was the learner's licence issued? Type DD-MM-YYYY.",
                [_option(turn, "I don't remember", "issued", "")],
            )
        return _ask_trial(turn)
    if step == "issued":
        return _ask_trial(turn)
    if step == "trial":
        return _ask_pickup(turn)
    if step == "pickup":
        return _ask_time(turn)
    if step == "time":
        return _ask_instructor(turn)
    return _ask_consent(turn)


async def on_text(turn: Turn, text: str) -> Reply:
    """A typed answer while a flow is waiting for one."""
    flow = turn.chat.flow
    assert flow is not None
    step = flow["step"]
    if step == "callback":
        try:
            phone = normalize_phone(text)
        except InvalidPhoneError as exc:
            return Reply(text=str(exc), choices=[_stop(turn)])
        return await send_callback(turn, phone)
    answers = flow["answers"]
    if step == "name":
        if not text or len(text) > 250:
            return _ask(turn, "name", "Please type the learner's name.")
        answers["name"] = text
        return _ask(turn, "phone", "Which mobile number can we reach you on?")
    if step == "phone":
        try:
            answers["phone"] = normalize_phone(text)
        except InvalidPhoneError as exc:
            return _ask(turn, "phone", str(exc))
        return _ask_licence(turn)
    if step == "issued":
        try:
            issued = datetime.strptime(text.replace("/", "-"), "%d-%m-%Y").date()
        except ValueError:
            issued = None
        if issued is None or issued > datetime.now(IST).date():
            return _ask(
                turn,
                "issued",
                "Please type a past date as DD-MM-YYYY.",
                [_option(turn, "I don't remember", "issued", "")],
            )
        answers["issued"] = issued.isoformat()
        return _ask_trial(turn)
    if step == "pickup":
        answers["pickup"] = text[:250]
        return _ask_time(turn)
    if step == "time":
        answers["time"] = text[:200]
        return _ask_instructor(turn)
    return Reply(text="Please use one of the buttons above.", choices=[_stop(turn)])


async def start_callback(turn: Turn) -> Reply:
    context = await turn.context()
    turn.chat.flow = {"step": "callback", "answers": {}}
    choices = []
    if context is not None:
        profile = await turn.client.get_profile(bearer_token=context.bearer_token or "")
        choices.append(turn.button(f"Call me on {profile.phone}", "callback", phone=profile.phone))
    return Reply(
        text="Reply with your phone number if you agree to our office calling you back.",
        choices=[*choices, _stop(turn)],
    )


def offer_callback(turn: Turn, phone: str) -> Reply:
    """A number sent out of the blue still needs a clear yes."""
    return Reply(
        text=f"Should our office call you on {phone}?",
        choices=[turn.button("Yes, call me", "callback", phone=phone), _stop(turn)],
    )


async def send_callback(turn: Turn, phone: str) -> Reply:
    # Every attempt for this number reuses one key, so a retry cannot ask twice.
    key = turn.sessions.callback_key(
        turn.event.conversation_id, phone, f"tg-{turn.event.event_id}"
    )
    try:
        await request_assistance(
            turn.client,
            turn.guest_context(key),
            contact=phone,
            reason=CALLBACK_REASON,
            consent_given=True,
        )
    except (ApiClientError, httpx.HTTPError) as exc:
        if isinstance(exc, ApiClientError) and exc.status_code < 500:
            raise
        return Reply(
            text="I could not confirm that your request was saved. Press the button to try again.",
            choices=[turn.button("Try again", "callback", phone=phone), _stop(turn)],
        )
    turn.sessions.reset(turn.event.conversation_id)
    return Reply(
        text="Thank you. Our office will call you back on that number.",
        choices=GUEST_MENU_CHOICES,
    )
