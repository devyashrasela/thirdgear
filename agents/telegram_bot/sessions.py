"""In-process button tokens and typed-answer state for each private chat.

Telegram limits button data to 64 bytes, so buttons carry an opaque token and the
real choice stays here, bound to the sender and an expiry. Lost on restart.
"""

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

CHOICE_TTL_SECONDS = 600.0
TOKEN_PREFIX = "p:"


@dataclass
class Choice:
    sender: str
    expires_at: float
    action: str
    data: dict[str, Any]


@dataclass
class ChatSession:
    choices: dict[str, Choice] = field(default_factory=dict)
    # Set only while the bot is waiting for a typed answer or an enquiry step.
    flow: dict[str, Any] | None = None
    # Phone -> (write key, expiry) of a callback request that has not been confirmed yet.
    callback_keys: dict[str, tuple[str, float]] = field(default_factory=dict)
    # Recent natural-language turns kept briefly for follow-up context.
    history: list[dict[str, str]] = field(default_factory=list)

    def remember(self, role: str, content: str, *, limit: int = 6) -> None:
        cleaned = content.strip()
        if not cleaned or role not in ("user", "assistant"):
            return
        self.history.append({"role": role, "content": cleaned[:500]})
        if len(self.history) > limit:
            del self.history[:-limit]


class BotSessions:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._chats: dict[str, ChatSession] = {}

    def chat(self, conversation_id: str) -> ChatSession:
        return self._chats.setdefault(conversation_id, ChatSession())

    def reset(self, conversation_id: str) -> None:
        self._chats.pop(conversation_id, None)

    def button(
        self,
        conversation_id: str,
        sender: str,
        label: str,
        action: str,
        **data: Any,
    ) -> tuple[str, str]:
        """Register a choice and return the (label, callback data) pair."""
        chat = self.chat(conversation_id)
        now = self._clock()
        for stale in [t for t, c in chat.choices.items() if c.expires_at <= now]:
            del chat.choices[stale]
        token = TOKEN_PREFIX + secrets.token_hex(8)
        chat.choices[token] = Choice(sender, now + CHOICE_TTL_SECONDS, action, data)
        return label, token

    def callback_key(self, conversation_id: str, phone: str, new_key: str) -> str:
        """The key of a recent unconfirmed request for this number, else new_key."""
        keys = self.chat(conversation_id).callback_keys
        now = self._clock()
        if phone not in keys or keys[phone][1] <= now:
            keys[phone] = (new_key, now + CHOICE_TTL_SECONDS)
        return keys[phone][0]

    def resolve(self, conversation_id: str, sender: str, token: str) -> Choice | None:
        choice = self.chat(conversation_id).choices.get(token)
        if choice is None or choice.sender != sender or choice.expires_at <= self._clock():
            return None
        return choice
