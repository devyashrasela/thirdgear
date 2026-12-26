"""Shared confirmation-gated workflow for booking, moving, and cancelling lessons."""

import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.providers.groq_pool import GroqAllCoolingDownError
from shared.tools.catalogue import format_courses_menu, list_courses
from shared.tools.lessons import (
    BookingAttemptResult,
    available_slots,
    book_selected_slot,
    cancel_lesson,
    move_lesson,
)
from shared.workflows.confirmation import ConfirmationError, PendingConfirmation
from shared.workflows.state import ConversationState


class WorkflowReply(BaseModel):
    """Structured workflow turn output."""

    text: str
    awaiting_confirmation: bool = False
    confirmation_token: str | None = None
    booking_result: BookingAttemptResult | None = None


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
        )
        state.offered_slot_ids = [slot.slot_id for slot in resp.slots]
        if not resp.slots:
            return WorkflowReply(text="No slots are available for that window.")
        lines = [
            f"- {s.slot_id}: {s.starts_at.isoformat()} ({s.instructor_name}, {s.vehicle_label})"
            for s in resp.slots
        ]
        return WorkflowReply(text="Available slots:\n" + "\n".join(lines))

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
