"""Verified-self learner tools."""

from uuid import UUID

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import (
    BillingSummary,
    DocumentChecklist,
    EnrollmentListResponse,
    LearnerProfile,
    LicenceStatus,
    ProgressSummary,
)


class UnverifiedCallerError(PermissionError):
    """Raised when a private learner tool is called without a verified session."""


def _require_verified(context: RequestContext) -> str:
    if not context.verified or context.bearer_token is None:
        raise UnverifiedCallerError("Identity verification is required for learner records.")
    return context.bearer_token


async def my_profile(client: ThirdGearClient, context: RequestContext) -> LearnerProfile:
    """Fetch profile for a verified learner."""
    return await client.get_profile(bearer_token=_require_verified(context))


async def my_courses(
    client: ThirdGearClient, context: RequestContext
) -> EnrollmentListResponse:
    """Fetch active enrollments and remaining credits for a verified learner."""
    return await client.get_enrollments(bearer_token=_require_verified(context))


async def get_balance(
    client: ThirdGearClient,
    context: RequestContext,
    *,
    enrollment_id: UUID,
) -> BillingSummary:
    """Fetch learner billing balance only for a verified RequestContext."""
    return await client.get_balance(
        enrollment_id=enrollment_id,
        bearer_token=_require_verified(context),
    )


async def progress(client: ThirdGearClient, context: RequestContext) -> ProgressSummary:
    """Fetch lesson progress summary for a verified learner."""
    return await client.get_progress(bearer_token=_require_verified(context))


async def licence_status(client: ThirdGearClient, context: RequestContext) -> LicenceStatus:
    """Fetch LLR/DL licence stage for a verified learner."""
    return await client.get_licence(bearer_token=_require_verified(context))


async def pending_documents(
    client: ThirdGearClient, context: RequestContext
) -> DocumentChecklist:
    """Fetch document checklist for a verified learner."""
    return await client.get_documents(bearer_token=_require_verified(context))
