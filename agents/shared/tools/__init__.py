"""Shared typed tools for ThirdGear AI workers."""

from shared.tools.catalogue import (
    course_details,
    format_courses_menu,
    format_inr,
    list_courses,
    school_info,
)
from shared.tools.identity import open_session
from shared.tools.leads import (
    ConsentRequiredError,
    InvalidPhoneError,
    create_enquiry,
    normalize_phone,
    request_assistance,
)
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
    book_lesson,
    book_selected_slot,
    cancel_lesson,
    lesson_details,
    move_lesson,
    my_lessons,
    replacement_slots,
    upcoming_lessons,
)

__all__ = [
    "BookingAttemptResult",
    "ConsentRequiredError",
    "UnverifiedCallerError",
    "InvalidPhoneError",
    "available_slots",
    "book_lesson",
    "normalize_phone",
    "open_session",
    "replacement_slots",
    "upcoming_lessons",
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
