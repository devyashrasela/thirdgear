"""Verified-self learner tools."""

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import (
    BillingSummary,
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


async def get_balance(client: ThirdGearClient, context: RequestContext) -> BillingSummary:
    """Fetch learner billing balance only for a verified RequestContext."""
    return await client.get_balance(bearer_token=_require_verified(context))


async def progress(client: ThirdGearClient, context: RequestContext) -> ProgressSummary:
    """Combine completed lessons and enrollment credits into a progress summary."""
    token = _require_verified(context)
    done = await client.get_progress(bearer_token=token)
    enrollments = await client.get_enrollments(bearer_token=token)
    return ProgressSummary(
        completed_lessons=len(done.items),
        total_lessons=sum(item.credit_summary.total for item in enrollments.items),
        latest_note=done.items[0].feedback.notes if done.items else None,
    )


async def licence_status(client: ThirdGearClient, context: RequestContext) -> LicenceStatus:
    """Fetch LLR/DL licence stage for a verified learner."""
    return await client.get_licence(bearer_token=_require_verified(context))


async def pending_documents(client: ThirdGearClient, context: RequestContext) -> list[str]:
    """List the required documents that reception has not checked yet."""
    checked = await client.get_documents(bearer_token=_require_verified(context))
    return [kind for kind in ("identity", "address", "photo") if kind not in checked]
