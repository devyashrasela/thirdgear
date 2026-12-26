"""Consent-gated enquiry and staff assistance tools."""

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


async def create_enquiry(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    name: str,
    phone: str,
    consent_given: bool,
    course_id: UUID | None = None,
    preferred_time: str | None = None,
    pickup_area: str | None = None,
    trial_requested: bool = False,
) -> EnquiryResponse:
    """Create a lead once per confirmed intent after verifying explicit consent."""
    if not consent_given:
        raise ConsentRequiredError("Explicit consent is required before creating an enquiry.")

    payload = CreateEnquiryRequest(
        name=name.strip(),
        phone=phone.strip(),
        course_id=course_id,
        preferred_time=preferred_time,
        pickup_area=pickup_area,
        trial_requested=trial_requested,
        consent_given=True,
        source=context.channel,
    )
    return await client.create_enquiry(payload, idempotency_key=context.intent_id)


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
        consent_given=True,
    )
    return await client.request_assistance(payload, idempotency_key=context.intent_id)
