"""One Telegram turn and the menus shared by every flow."""

from dataclasses import dataclass
from typing import Any

from shared.channels.context import RequestContext
from shared.channels.events import IncomingEvent, Reply
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.tools.identity import open_session
from shared.workflows.graph import ConversationWorkflow
from telegram_bot.sessions import BotSessions, ChatSession

GUEST_MENU_CHOICES: list[tuple[str, str]] = [
    ("View Courses", "menu:courses"),
    ("Enquire / Trial Lesson", "menu:enquire"),
    ("Request Callback", "menu:human"),
]

LEARNER_MENU_CHOICES: list[tuple[str, str]] = [
    ("My Lessons", "menu:lessons"),
    ("Book a Lesson", "menu:book"),
    ("Move a Lesson", "menu:move"),
    ("Cancel a Lesson", "menu:cancel"),
    ("Fee Balance", "menu:balance"),
    ("Progress", "menu:progress"),
    ("Licence Status", "menu:licence"),
    ("Documents", "menu:documents"),
    ("View Courses", "menu:courses"),
    ("Request Callback", "menu:human"),
    ("Unlink Account", "menu:unlink"),
]

NOT_LINKED_TEXT = "Your account is not linked yet. Choose 'Connect Telegram' in the web portal."


@dataclass
class Turn:
    event: IncomingEvent
    client: ThirdGearClient
    workflow: ConversationWorkflow
    sessions: BotSessions

    @property
    def chat(self) -> ChatSession:
        return self.sessions.chat(self.event.conversation_id)

    def button(self, label: str, action: str, **data: Any) -> tuple[str, str]:
        return self.sessions.button(
            self.event.conversation_id,
            self.event.external_user_id,
            label,
            action,
            **data,
        )

    async def context(self) -> RequestContext | None:
        """Sign the sender in, or None for a guest."""
        try:
            return await open_session(
                self.client,
                channel="telegram",
                external=self.event.external_user_id,
                conversation_id=self.event.conversation_id,
                intent_id=f"tg-{self.event.event_id}",
            )
        except ApiClientError as exc:
            # Only "not linked" and "not allowed" mean a guest; anything else is a fault.
            if exc.code == "LINK_REQUIRED" or exc.status_code == 403:
                return None
            raise

    def guest_context(self, intent_id: str) -> RequestContext:
        return RequestContext(
            channel="telegram",
            conversation_id=self.event.conversation_id,
            intent_id=intent_id,
        )


def not_linked() -> Reply:
    return Reply(text=NOT_LINKED_TEXT, choices=GUEST_MENU_CHOICES)
