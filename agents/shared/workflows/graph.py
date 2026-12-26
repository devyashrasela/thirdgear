"""Shared confirmation-gated workflow for booking, moving, and cancelling lessons."""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import AvailabilitySlot
from shared.providers.groq_pool import GroqAllCoolingDownError
from shared.tools.catalogue import format_courses_menu, list_courses
from shared.tools.learner import my_courses
from shared.tools.lessons import (
    BookingAttemptResult,
    available_slots,
    book_selected_slot,
    cancel_lesson,
    format_ist,
    lesson_details,
    move_lesson,
    replacement_slots,
)
from shared.workflows.confirmation import ConfirmationError, PendingConfirmation
from shared.workflows.state import ConversationState


class LessonProposal(BaseModel):
    """Facts to read back before asking the learner to confirm."""

    action: Literal["book_lesson", "move_lesson", "cancel_lesson"]
    starts_at: datetime
    previous_starts_at: datetime | None = None
    instructor_name: str | None = None
    vehicle_label: str | None = None
    pickup_requested: bool = False
    credit_cost: int = 0


class WorkflowError(Exception):
    """A proposal that cannot be made; the message is safe to show the learner."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class WorkflowReply(BaseModel):
    """Structured workflow turn output."""

    text: str
    awaiting_confirmation: bool = False
    confirmation_token: str | None = None
    booking_result: BookingAttemptResult | None = None
    slots: list[AvailabilitySlot] = []
    proposal: LessonProposal | None = None


class ConversationWorkflow:
    """Propose-then-confirm execution loop preventing duplicate or stale mutations."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._states: dict[str, ConversationState] = {}

    def get_state(self, conversation_id: str) -> ConversationState:
        """Return or initialize state for one conversation."""
        if conversation_id not in self._states:
            self._states[conversation_id] = ConversationState(conversation_id=conversation_id)
        return self._states[conversation_id]

    def reset_conversation(self, conversation_id: str) -> None:
        """Clear all state on hangup or explicit reset."""
        self._states.pop(conversation_id, None)

    async def offer_slots(
        self,
        client: ThirdGearClient,
        context: RequestContext,
        *,
        enrollment_id: UUID,
        date: str,
        from_time: str,
        to_time: str,
        preference: str | None = None,
    ) -> WorkflowReply:
        """Fetch current availability and record offered slot IDs in state."""
        state = self.get_state(context.conversation_id)
        state.set_actor(context.actor_id)
        resp = await available_slots(
            client,
            context,
            enrollment_id=enrollment_id,
            date=date,
            from_time=from_time,
            to_time=to_time,
            preference=preference,
        )
        self._remember(state, resp.slots)
        if not resp.slots:
            return WorkflowReply(text="No slots are available for that window.")
        lines = [
            f"- {s.slot_id}: {s.starts_at.isoformat()} ({s.instructor_name}, {s.vehicle_label})"
            for s in resp.slots
        ]
        return WorkflowReply(text="Available slots:\n" + "\n".join(lines), slots=resp.slots)

    async def offer_replacement_slots(
        self,
        client: ThirdGearClient,
        context: RequestContext,
        *,
        booking_id: UUID,
        date: str,
        preference: str | None = None,
    ) -> WorkflowReply:
        """Offer slots an existing lesson can move to."""
        state = self.get_state(context.conversation_id)
        state.set_actor(context.actor_id)
        slots = await replacement_slots(
            client, context, booking_id=booking_id, date=date, preference=preference
        )
        self._remember(state, slots)
        return WorkflowReply(text=f"{len(slots)} slots available.", slots=slots)

    @staticmethod
    def _remember(state: ConversationState, slots: list[AvailabilitySlot]) -> None:
        state.clear_pending()  # A new offer requires a new confirmation.
        state.offered_slot_ids = [slot.slot_id for slot in slots]
        state.offered_slots = {slot.slot_id: slot for slot in slots}

    def _offered(self, context: RequestContext, slot_id: str) -> AvailabilitySlot:
        state = self.get_state(context.conversation_id)
        state.set_actor(context.actor_id)
        slot = state.offered_slots.get(slot_id)
        if slot is None:
            raise WorkflowError("SLOT_NOT_OFFERED", "Please search for free times again.")
        return slot

    async def propose_booking(
        self,
        client: ThirdGearClient,
        context: RequestContext,
        *,
        enrollment_id: UUID,
        slot_id: str,
        pickup_requested: bool = False,
    ) -> WorkflowReply:
        """Propose booking an offered slot. context.intent_id becomes the write key."""
        slot = self._offered(context, slot_id)
        enrollments = await my_courses(client, context)
        chosen = next((e for e in enrollments.items if e.id == enrollment_id), None)
        if chosen is None:
            raise WorkflowError("NOT_FOUND", "That course is not on your account.")
        if chosen.credit_summary.remaining_unreserved <= 0:
            raise WorkflowError(
                "NO_CREDITS",
                "All lessons on this course are used. Our office can arrange an extra lesson.",
            )
        pickup = "with home pick-up" if pickup_requested else "without pick-up"
        reply = self.propose_action(
            context,
            action="book_lesson",
            arguments={
                "enrollment_id": str(enrollment_id),
                "slot_id": slot_id,
                "pickup_requested": pickup_requested,
            },
            summary=(
                f"Book {format_ist(slot.starts_at)} with {slot.instructor_name} in "
                f"{slot.vehicle_label}, {pickup}. It uses 1 lesson of "
                f"{chosen.credit_summary.remaining_unreserved} left."
            ),
        )
        reply.proposal = LessonProposal(
            action="book_lesson",
            starts_at=slot.starts_at,
            instructor_name=slot.instructor_name,
            vehicle_label=slot.vehicle_label,
            pickup_requested=pickup_requested,
            credit_cost=1,
        )
        return reply

    async def propose_move(
        self,
        client: ThirdGearClient,
        context: RequestContext,
        *,
        booking_id: UUID,
        slot_id: str,
    ) -> WorkflowReply:
        """Propose moving a lesson to an offered slot."""
        slot = self._offered(context, slot_id)
        lesson = await lesson_details(client, context, booking_id=booking_id)
        reply = self.propose_action(
            context,
            action="move_lesson",
            arguments={
                "booking_id": str(booking_id),
                "slot_id": slot_id,
                "expected_version": lesson.version,
            },
            expected_version=lesson.version,
            summary=(
                f"Move your lesson from {format_ist(lesson.starts_at)} to "
                f"{format_ist(slot.starts_at)} with {slot.instructor_name} in "
                f"{slot.vehicle_label}."
            ),
        )
        reply.proposal = LessonProposal(
            action="move_lesson",
            starts_at=slot.starts_at,
            previous_starts_at=lesson.starts_at,
            instructor_name=slot.instructor_name,
            vehicle_label=slot.vehicle_label,
        )
        return reply

    async def propose_cancel(
        self, client: ThirdGearClient, context: RequestContext, *, booking_id: UUID
    ) -> WorkflowReply:
        """Propose cancelling a lesson, showing the current credit cost."""
        lesson = await lesson_details(client, context, booking_id=booking_id)
        cost = lesson.cancellation_credit_cost
        reply = self.propose_action(
            context,
            action="cancel_lesson",
            arguments={
                "booking_id": str(booking_id),
                "expected_version": lesson.version,
                "accepted_credit_cost": cost,
            },
            expected_version=lesson.version,
            summary=(
                f"Cancel your lesson on {format_ist(lesson.starts_at)}. "
                + (
                    "It is less than 3 hours away, so it still counts as used."
                    if cost
                    else "No lesson is lost."
                )
            ),
        )
        reply.proposal = LessonProposal(
            action="cancel_lesson",
            starts_at=lesson.starts_at,
            instructor_name=lesson.instructor_name,
            vehicle_label=lesson.vehicle_label,
            credit_cost=cost,
        )
        return reply

    def discard_pending(self, conversation_id: str) -> None:
        """Drop an unconfirmed proposal after a refusal or correction."""
        self.get_state(conversation_id).clear_pending()

    def propose_action(
        self,
        context: RequestContext,
        *,
        action: str,
        arguments: dict[str, Any],
        summary: str,
        expected_version: int | None = None,
    ) -> WorkflowReply:
        """Bind a pending action to actor, exact payload, version, and 2-minute TTL."""
        state = self.get_state(context.conversation_id)
        state.set_actor(context.actor_id)
        token = f"confirm:{context.intent_id}"
        pending = PendingConfirmation.create(
            token=token,
            actor_id=context.actor_id,
            action=action,
            arguments=arguments,
            idempotency_key=context.intent_id,
            expected_version=expected_version,
            clock=self._clock,
        )
        # The same action may already have been saved by an attempt that never answered.
        pending.idempotency_key = state.unresolved_keys.get(
            pending.action_hash, pending.idempotency_key
        )
        state.intent = action
        state.arguments = dict(arguments)
        state.pending_confirmation = pending
        return WorkflowReply(
            text=f"{summary} Please confirm to proceed.",
            awaiting_confirmation=True,
            confirmation_token=token,
        )

    async def confirm_and_execute(
        self,
        client: ThirdGearClient,
        context: RequestContext,
        *,
        token: str | None = None,
    ) -> WorkflowReply:
        """Validate the bound confirmation and execute the mutation at most once."""
        state = self.get_state(context.conversation_id)
        pending = state.pending_confirmation
        if pending is None:
            raise ConfirmationError("There is no pending action to confirm.")

        if pending.idempotency_key in state.committed_intent_ids:
            state.clear_pending()
            raise ConfirmationError("This action was already executed.")

        pending.validate_for(
            actor_id=context.actor_id,
            action=pending.action,
            arguments=state.arguments,
            token=token,
            expected_version=pending.expected_version,
            clock=self._clock,
        )

        # A retry can arrive in a later turn; every attempt must carry the first key.
        context = context.model_copy(update={"intent_id": pending.idempotency_key})
        args = state.arguments
        if pending.action == "book_lesson":
            if not context.bearer_token:
                raise ConfirmationError("Authentication is required to book a lesson.")
            result = await book_selected_slot(
                client,
                enrollment_id=UUID(str(args["enrollment_id"])),
                slot_id=str(args["slot_id"]),
                pickup_requested=bool(args.get("pickup_requested", False)),
                bearer_token=context.bearer_token,
                idempotency_key=pending.idempotency_key,
            )
        elif pending.action == "move_lesson":
            result = await move_lesson(
                client,
                context,
                booking_id=UUID(str(args["booking_id"])),
                slot_id=str(args["slot_id"]),
                expected_version=int(args["expected_version"]),
            )
        elif pending.action == "cancel_lesson":
            result = await cancel_lesson(
                client,
                context,
                booking_id=UUID(str(args["booking_id"])),
                expected_version=int(args["expected_version"]),
                accepted_credit_cost=int(args["accepted_credit_cost"]),
            )
        else:
            raise ConfirmationError(f"Unsupported action: {pending.action}")

        if result.outcome != "conflict":
            state.committed_intent_ids.add(pending.idempotency_key)
        state.clear_pending()
        return WorkflowReply(text=result.message, booking_result=result)

    async def fallback_on_groq_outage(
        self, client: ThirdGearClient, err: GroqAllCoolingDownError
    ) -> WorkflowReply:
        """Answer known catalogue menus from backend when all Groq keys are cooling down."""
        courses = await list_courses(client)
        menu = format_courses_menu(courses)
        return WorkflowReply(
            text=(
                "Our AI assistant is temporarily busy, but here are our current courses:\n"
                f"{menu}\n"
                f"You can retry in about {int(err.retry_after_seconds)}s or ask for a staff callback."
            )
        )
