"""Voice session greeting and shared catalogue delegation."""

from shared.client.api import ThirdGearClient
from shared.tools.catalogue import format_courses_menu, list_courses


async def build_phone_greeting(client: ThirdGearClient) -> str:
    """Build the inbound phone greeting using the shared course catalogue tool."""
    courses = await list_courses(client)
    menu = format_courses_menu(courses)
    return (
        "Hello, welcome to ThirdGear Driving School. "
        "Here are our current courses and fees:\n"
        f"{menu}\n"
        "Which course would you like to know more about?"
    )
