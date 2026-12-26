"""Voice DTMF identity verification flow kept isolated from shared workflows."""

from dataclasses import dataclass, field
from uuid import UUID

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.tools.identity import open_session


@dataclass
class DtmfIdentityState:
    """Per-call verification state; never populated from caller ID or spoken names."""

    room_id: str
    phone: str | None = None
    dtmf_buffer: str = ""
    bearer_token: str | None = None
    actor_id: UUID | None = None
    verified: bool = field(default=False)
    # Kept for this call only, to renew the 15-minute token. Never printed.
    code: str | None = field(default=None, repr=False)

    def clear(self) -> None:
        """Erase identity and DTMF digits on hangup, timeout, or identity change."""
        self.phone = None
        self.dtmf_buffer = ""
        self.bearer_token = None
        self.actor_id = None
        self.verified = False
        self.code = None


class VoiceIdentityFlow:
    """Collect phone + 6-digit DTMF code and exchange it for a scoped session token."""

    def __init__(self, room_id: str, *, code_length: int = 6) -> None:
        self.state = DtmfIdentityState(room_id=room_id)
        self._code_length = code_length
        self.error_code: str | None = None

    def set_phone(self, phone: str) -> None:
        """Record the caller-provided phone number and reset any prior verification."""
        self.state.clear()
        self.state.phone = phone.strip()

    def push_dtmf_digit(self, digit: str) -> str | None:
        """Append one DTMF key ('0'-'9', '#', '*') and return code when ready."""
        if digit == "#":
            code = self.state.dtmf_buffer
            self.state.dtmf_buffer = ""
            return code
        if digit == "*":
            self.state.dtmf_buffer = ""
            return None
        if digit.isdigit() and len(self.state.dtmf_buffer) < self._code_length:
            self.state.dtmf_buffer += digit
            if len(self.state.dtmf_buffer) == self._code_length:
                code = self.state.dtmf_buffer
                self.state.dtmf_buffer = ""
                return code
        return None

    async def verify(self, client: ThirdGearClient, *, code: str) -> bool:
        """Exchange caller + DTMF code via POST /agent/session.

        `state.phone` is only the rate-limit and session key the backend stores as
        `external`; identity comes from the code alone.
        """
        self.error_code = None
        if not self.state.phone or len(code) < 4:
            return False
        try:
            context = await open_session(
                client,
                channel="voice",
                external=self.state.phone,
                conversation_id=self.state.room_id,
                intent_id="verify",
                code=code,
            )
        except ApiClientError as exc:
            self.error_code = exc.code
            self.state.bearer_token = None
            self.state.actor_id = None
            self.state.verified = False
            return False

        self.state.bearer_token = context.bearer_token
        self.state.actor_id = context.actor_id
        self.state.verified = True
        self.state.code = code
        return True

    def to_context(self, *, intent_id: str) -> RequestContext:
        """Build a trusted RequestContext from the current verification state."""
        return RequestContext(
            channel="voice",
            conversation_id=self.state.room_id,
            intent_id=intent_id,
            bearer_token=self.state.bearer_token,
            actor_id=self.state.actor_id,
        )
