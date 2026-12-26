"""Public catalogue tools shared by voice and messaging channels."""

from uuid import UUID

from shared.client.api import ThirdGearClient
from shared.client.schemas import CourseListResponse, CourseSummary, SchoolInfo


async def school_info(client: ThirdGearClient) -> SchoolInfo:
    """Fetch public school summary from GET /school."""
    return await client.get_school()


def format_inr(paise: int) -> str:
    """Format integer paise as whole INR with Indian-style or standard grouping."""
    rupees = paise // 100
    remainder = paise % 100
    if remainder:
        return f"₹{rupees:,}.{remainder:02d}"
    return f"₹{rupees:,}"


async def list_courses(client: ThirdGearClient) -> CourseListResponse:
    """Fetch public course catalogue from the backend API."""
    return await client.list_courses()


async def course_details(client: ThirdGearClient, course_id: UUID) -> CourseSummary:
    """Fetch public details for a single course."""
    return await client.get_course(course_id)


def format_courses_menu(courses: CourseListResponse) -> str:
    """Render deterministic course and fee summary shared across all channels."""
    if not courses.items:
        return "No courses are currently available."

    lines = []
    for course in courses.items:
        fee = format_inr(course.fee_paise)
        lessons = course.included_road_lessons or course.lessons
        per_lesson = course.pricing_unit == "lesson" or (
            course.pricing_unit is None and lessons == 1
        )
        unit = "per lesson" if per_lesson else "total"
        if lessons and not per_lesson:
            details = f"{lessons} road lessons, {course.lesson_minutes} min each"
        else:
            details = f"{course.lesson_minutes} min lesson"
        lines.append(f"- {course.name}: {fee} ({unit}) — {details}")
    return "\n".join(lines)
