"""Voice DTMF identity verification flow kept isolated from shared workflows."""

from dataclasses import dataclass, field
from uuid import UUID

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.errors import ApiClientError
from shared.client.schemas import AgentSessionRequest


@dataclass
class DtmfIdentityState:
    """Per-call verification state; never populated from caller ID or spoken names."""

    room_id: str
    phone: str | None = None
    dtmf_buffer: str = ""
    bearer_token: str | None = None
    actor_id: UUID | None = None
    verified: bool = field(default=False)

    def clear(self) -> None:
        """Erase identity and DTMF digits on hangup, timeout, or identity change."""
        self.phone = None
        self.dtmf_buffer = ""
        self.bearer_token = None
        self.actor_id = None
        self.verified = False


class VoiceIdentityFlow:
    """Collect phone + 6-digit DTMF code and exchange it for a scoped session token."""

    def __init__(self, room_id: str, *, code_length: int = 6) -> None:
        self.state = DtmfIdentityState(room_id=room_id)
        self._code_length = code_length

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
        """Exchange phone + DTMF code via POST /agent/session."""
        if not self.state.phone or len(code) < 4:
            return False
        try:
            session = await client.exchange_agent_session(
                AgentSessionRequest(
                    channel="voice",
                    phone=self.state.phone,
                    code=code,
                )
            )
        except ApiClientError:
            self.state.bearer_token = None
            self.state.actor_id = None
            self.state.verified = False
            return False

        self.state.bearer_token = session.access_token
        self.state.actor_id = session.actor_id
        self.state.verified = True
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
