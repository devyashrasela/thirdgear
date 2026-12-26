"""Button-driven booking, moving and cancelling. No model is involved."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from shared.channels.context import RequestContext
from shared.channels.events import Reply
from shared.client.schemas import AvailabilitySlot, BookingResponse
from shared.tools.catalogue import format_inr
from shared.tools.learner import my_courses
from shared.tools.lessons import IST, format_ist, lesson_details, upcoming_lessons
from shared.workflows.graph import WorkflowReply
from telegram_bot.turn import LEARNER_MENU_CHOICES, Turn

_WINDOWS = {
    "Morning (6 AM to 12 PM)": ("06:00", "12:00"),
    "Afternoon (12 to 5 PM)": ("12:00", "17:00"),
    "Evening (5 to 8 PM)": ("17:00", "20:00"),
}
_DAYS_AHEAD = 7
_MAX_SLOTS = 8


def _menu(text: str) -> Reply:
    return Reply(text=text, choices=LEARNER_MENU_CHOICES)


def lesson_line(lesson: BookingResponse) -> str:
    extra = ", ".join(x for x in (lesson.instructor_name, lesson.vehicle_label) if x)
    kind = "driving test" if lesson.kind == "test" else lesson.kind
    label = "" if kind == "lesson" else f" [{kind}]"
    status = lesson.status.replace("_", " ")
    return f"{format_ist(lesson.starts_at)}{label} ({status})" + (f" - {extra}" if extra else "")


def _short(value: datetime) -> str:
    return value.astimezone(IST).strftime("%a %d %b, %I:%M %p")


async def show_lessons(turn: Turn, context: RequestContext) -> Reply:
    lessons = await upcoming_lessons(turn.client, context)
    if not lessons:
        return _menu("You have no upcoming lessons.")
    return _menu("Your lessons:\n" + "\n".join(f"• {lesson_line(b)}" for b in lessons[:10]))


async def start_booking(turn: Turn, context: RequestContext) -> Reply:
    enrollments = (await my_courses(turn.client, context)).items
    open_courses = [e for e in enrollments if e.credit_summary.remaining_unreserved > 0]
    if not open_courses:
        prices = {e.extra_lesson_paise for e in enrollments if e.extra_lesson_paise}
        price = f" ({format_inr(min(prices))} each)" if prices else ""
        return Reply(
            text=(
                "You have no lessons left to book. Our office can arrange a course "
                f"or an extra lesson{price}."
            ),
            choices=[("Request Callback", "menu:human"), *LEARNER_MENU_CHOICES[:1]],
        )
    if len(open_courses) == 1:
        return pick_date(turn, {"enrollment_id": str(open_courses[0].id)})
    return Reply(
        text="Which course is this lesson for?",
        choices=[
            turn.button(
                f"{e.course} ({e.credit_summary.remaining_unreserved} left)",
                "course",
                enrollment_id=str(e.id),
            )
            for e in open_courses
        ],
    )


async def choose_lesson(turn: Turn, context: RequestContext, action: str) -> Reply:
    """List the lessons that can be moved ('move') or cancelled ('cancel')."""
    lessons = [b for b in await upcoming_lessons(turn.client, context) if b.kind != "test"]
    if not lessons:
        return _menu(f"You have no lessons to {action}.")
    return Reply(
        text=f"Which lesson do you want to {action}?",
        choices=[
            turn.button(_short(b.starts_at), action, booking_id=str(b.id)) for b in lessons[:8]
        ],
    )


def pick_date(turn: Turn, target: dict[str, Any]) -> Reply:
    today = datetime.now(IST).date()
    days = [today + timedelta(days=n) for n in range(_DAYS_AHEAD)]
    return Reply(
        text="Which day?",
        choices=[
            turn.button(f"{day:%a %d %b}", "date", date=day.isoformat(), **target) for day in days
        ],
    )


def pick_window(turn: Turn, data: dict[str, Any]) -> Reply:
    choices = [turn.button(label, "window", window=label, **data) for label in _WINDOWS]
    if not data.get("preference"):
        choices.append(
            turn.button("Woman instructor only", "date", **{**data, "preference": "female"})
        )
    prefix = "Woman instructor. " if data.get("preference") else ""
    return Reply(text=f"{prefix}What time of day?", choices=choices)


def _spread(slots: list[AvailabilitySlot]) -> list[AvailabilitySlot]:
    """Keep a few well separated start times from the 15 minute grid."""
    picked: list[AvailabilitySlot] = []
    for slot in sorted(slots, key=lambda s: s.starts_at):
        if not picked or slot.starts_at - picked[-1].starts_at >= timedelta(minutes=45):
            picked.append(slot)
    return picked[:_MAX_SLOTS]


async def show_slots(turn: Turn, context: RequestContext, data: dict[str, Any]) -> Reply:
    start, end = _WINDOWS[data["window"]]
    if "booking_id" in data:
        offered = await turn.workflow.offer_replacement_slots(
            turn.client,
            context,
            booking_id=UUID(data["booking_id"]),
            date=data["date"],
            preference=data.get("preference"),
        )
        slots = [
            s for s in offered.slots if start <= f"{s.starts_at.astimezone(IST):%H:%M}" < end
        ]
    else:
        offered = await turn.workflow.offer_slots(
            turn.client,
            context,
            enrollment_id=UUID(data["enrollment_id"]),
            date=data["date"],
            from_time=start,
            to_time=end,
            preference=data.get("preference"),
        )
        slots = offered.slots
    base = {k: v for k, v in data.items() if k != "window"}
    if not slots:
        return Reply(
            text="Nothing is free then. Try another time or day.",
            choices=[
                turn.button("Other time", "date", **base),
                turn.button(
                    "Other day",
                    "days",
                    **{k: v for k, v in base.items() if k != "date"},
                ),
                ("Request Callback", "menu:human"),
            ],
        )
    choices = [
        turn.button(
            f"{s.starts_at.astimezone(IST):%I:%M %p} · {s.instructor_name} · {s.vehicle_label}",
            "slot",
            slot_id=s.slot_id,
            **base,
        )
        for s in _spread(slots)
    ]
    choices.append(turn.button("Other time", "date", **base))
    return Reply(text=f"Free times on {data['date']}:", choices=choices)


def confirmation(turn: Turn, proposed: WorkflowReply) -> Reply:
    return Reply(
        text=proposed.text,
        choices=[
            ("Yes, confirm", proposed.confirmation_token or ""),
            turn.button("No, leave it", "abort"),
        ],
    )


async def pick_slot(turn: Turn, context: RequestContext, data: dict[str, Any]) -> Reply:
    if "booking_id" in data:
        proposed = await turn.workflow.propose_move(
            turn.client, context, booking_id=UUID(data["booking_id"]), slot_id=data["slot_id"]
        )
        return confirmation(turn, proposed)
    if "pickup" not in data:
        return Reply(
            text="Do you need a home pick-up? We use the address on your record.",
            choices=[
                turn.button("Home pick-up", "slot", **data, pickup=True),
                turn.button("I'll come to the school", "slot", **data, pickup=False),
            ],
        )
    proposed = await turn.workflow.propose_booking(
        turn.client,
        context,
        enrollment_id=UUID(data["enrollment_id"]),
        slot_id=data["slot_id"],
        pickup_requested=data["pickup"],
    )
    return confirmation(turn, proposed)


async def start_move(turn: Turn, context: RequestContext, booking_id: str) -> Reply:
    lesson = await lesson_details(turn.client, context, booking_id=UUID(booking_id))
    late = lesson.starts_at - datetime.now(IST) < timedelta(hours=3)
    if late and lesson.status != "needs_reassignment":
        return Reply(
            text="That lesson is less than 3 hours away, so please ask our office to move it.",
            choices=[("Request Callback", "menu:human"), ("Cancel a Lesson", "menu:cancel")],
        )
    return pick_date(turn, {"booking_id": booking_id})


async def cancel_proposal(turn: Turn, context: RequestContext, booking_id: str) -> Reply:
    proposed = await turn.workflow.propose_cancel(
        turn.client, context, booking_id=UUID(booking_id)
    )
    return confirmation(turn, proposed)


async def handle_choice(
    turn: Turn, context: RequestContext, action: str, data: dict[str, Any]
) -> Reply:
    if action == "course":
        return pick_date(turn, data)
    if action == "days":
        return pick_date(turn, data)
    if action == "date":
        return pick_window(turn, data)
    if action == "window":
        return await show_slots(turn, context, data)
    if action == "slot":
        return await pick_slot(turn, context, data)
    if action == "move":
        return await start_move(turn, context, data["booking_id"])
    return await cancel_proposal(turn, context, data["booking_id"])
