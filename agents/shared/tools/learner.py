"""Verified-self learner tools."""

from uuid import UUID

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import BillingSummary


class UnverifiedCallerError(PermissionError):
    """Raised when a private learner tool is called without a verified session."""


async def get_balance(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    enrollment_id: UUID,
) -> BillingSummary:
    """Fetch learner billing balance only for a verified RequestContext."""
    if not context.verified or context.bearer_token is None:
        raise UnverifiedCallerError("Identity verification is required to read your balance.")

    return await client.get_balance(
        enrollment_id=enrollment_id,
        bearer_token=context.bearer_token,
    )
