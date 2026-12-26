"""Shared typed tools for ThirdGear AI workers."""

from shared.tools.catalogue import (
    course_details,
    format_courses_menu,
    format_inr,
    list_courses,
    school_info,
)
from shared.tools.leads import ConsentRequiredError, create_enquiry, request_assistance
from shared.tools.learner import (
    UnverifiedCallerError,
    get_balance,
    licence_status,
    my_courses,
    my_profile,
    pending_documents,
    progress,
)
from shared.tools.lessons import (
    BookingAttemptResult,
    available_slots,
    book_selected_slot,
    cancel_lesson,
    lesson_details,
    move_lesson,
    my_lessons,
)

__all__ = [
    "BookingAttemptResult",
    "ConsentRequiredError",
    "UnverifiedCallerError",
    "available_slots",
    "book_selected_slot",
    "cancel_lesson",
    "course_details",
    "create_enquiry",
    "format_courses_menu",
    "format_inr",
    "get_balance",
    "lesson_details",
    "licence_status",
    "list_courses",
    "move_lesson",
    "my_courses",
    "my_lessons",
    "my_profile",
    "pending_documents",
    "progress",
    "request_assistance",
    "school_info",
]
