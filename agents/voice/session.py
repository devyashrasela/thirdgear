"""Voice session greeting, interruption handling, expired-token recovery, and hangup."""

from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.tools.catalogue import format_courses_menu, list_courses
from shared.workflows.graph import ConversationWorkflow
from voice.identity import VoiceIdentityFlow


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


class VoiceSessionManager:
    """Coordinate per-call voice state, interruptions, token expiry, and hangup cleanup."""

    def __init__(self, room_id: str, *, workflow: ConversationWorkflow | None = None) -> None:
        self.room_id = room_id
        self.identity = VoiceIdentityFlow(room_id=room_id)
        self.workflow = workflow or ConversationWorkflow()
        self.interrupted = False

    def on_user_barge_in(self) -> None:
        """Stop pending speech on interruption without altering committed records."""
        self.interrupted = True

    def on_hangup(self) -> None:
        """Clear identity and pending workflow state when the caller disconnects."""
        self.identity.state.clear()
        self.workflow.reset_conversation(self.room_id)

    def handle_api_error(self, exc: ApiClientError) -> str:
        """Map 401 TOKEN_EXPIRED to re-verification and clear stale credentials."""
        if exc.status_code == 401:
            self.identity.state.bearer_token = None
            self.identity.state.verified = False
            return "Your verification expired. Please enter your 6-digit code again."
        return exc.message
