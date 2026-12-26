"""Consent-gated enquiry and staff assistance tools."""

import re
from datetime import date
from uuid import UUID

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import (
    AssistanceRequest,
    AssistanceResponse,
    CreateEnquiryRequest,
    EnquiryResponse,
)


class ConsentRequiredError(ValueError):
    """Raised when an enquiry or callback is attempted without explicit consent."""


class InvalidPhoneError(ValueError):
    """Raised when a phone number cannot be read as an international number."""


def normalize_phone(raw: str) -> str:
    """Return +<country><number>; ten-digit and 0-prefixed numbers are taken as Indian."""
    text = raw.strip()
    digits = re.sub(r"[\s\-().]", "", text)
    if not re.fullmatch(r"\+?\d+", digits):
        raise InvalidPhoneError("Please give the phone number using digits only.")
    # Hindi and Marathi keyboards type their own numerals.
    digits = "".join(c if c == "+" else str(int(c)) for c in digits)
    if not digits.startswith("+"):
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) == 10:
            digits = "+91" + digits
        elif len(digits) == 12 and digits.startswith("91"):
            digits = "+" + digits
    # Indian mobiles are ten digits starting 6 to 9; nothing else can be called back.
    if digits.startswith("+91") and not re.fullmatch(r"\+91[6-9]\d{9}", digits):
        raise InvalidPhoneError("Please give a 10-digit mobile number.")
    if not re.fullmatch(r"\+[1-9]\d{7,14}", digits):
        raise InvalidPhoneError("Please give a 10-digit mobile number.")
    return digits


def enquiry_notes(
    *,
    notes: str = "",
    trial_requested: bool = False,
    preferred_time: str = "",
    has_learner_licence: bool | None = None,
    woman_instructor: bool = False,
    pickup_area: str = "",
) -> str:
    """Fold the answers the backend has no column for into the office notes."""
    parts = []
    if trial_requested:
        parts.append("Wants a trial lesson.")
    if preferred_time.strip():
        parts.append(f"Preferred time: {preferred_time.strip()}.")
    if pickup_area.strip():
        parts.append("Wants home pick-up.")
    if has_learner_licence is not None:
        parts.append(f"Learner's licence: {'yes' if has_learner_licence else 'no'}.")
    if woman_instructor:
        parts.append("Prefers a woman instructor.")
    if notes.strip():
        parts.append(notes.strip())
    return " ".join(parts)[:1000]


async def create_enquiry(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    name: str,
    phone: str,
    course_id: UUID,
    consent_given: bool,
    pickup_area: str = "",
    notes: str = "",
    licence_holder: bool = False,
    preferred_time: str = "",
    trial_requested: bool = False,
    has_learner_licence: bool | None = None,
    learner_licence_issued_on: date | None = None,
    woman_instructor: bool = False,
) -> EnquiryResponse:
    """Create a lead once per confirmed intent after verifying explicit consent."""
    if not consent_given:
        raise ConsentRequiredError("Explicit consent is required before creating an enquiry.")

    source = "phone" if context.channel == "voice" else "telegram"
    payload = CreateEnquiryRequest(
        name=name.strip(),
        phone=normalize_phone(phone),
        course_id=course_id,
        pickup=pickup_area.strip()[:250],
        notes=enquiry_notes(
            notes=notes,
            trial_requested=trial_requested,
            preferred_time=preferred_time,
            has_learner_licence=has_learner_licence,
            woman_instructor=woman_instructor,
            pickup_area=pickup_area,
        ),
        learner_licence_issued_on=learner_licence_issued_on,
        source=source,
        licence_holder=licence_holder,
        consent=True,
    )
    # The suffix keeps one intent ID from colliding across different operations.
    return await client.create_enquiry(payload, idempotency_key=f"{context.intent_id}:enquiry")


async def request_assistance(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    contact: str,
    reason: str,
    consent_given: bool,
) -> AssistanceResponse:
    """Create a staff callback request after confirming contact and consent."""
    if not consent_given:
        raise ConsentRequiredError("Explicit consent is required before requesting a callback.")

    payload = AssistanceRequest(
        contact=contact.strip(),
        reason=reason.strip(),
        consent=True,
    )
    return await client.request_assistance(
        payload, idempotency_key=f"{context.intent_id}:assist"
    )
