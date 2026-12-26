"""Exchange a trusted sender (and optional one-time code) for a RequestContext."""

import base64
import json
from typing import Literal
from uuid import UUID

from shared.channels.context import RequestContext
from shared.client.api import ThirdGearClient
from shared.client.schemas import AgentSessionRequest


def actor_from_token(token: str) -> UUID | None:
    """Read the user ID from the token the API just issued.

    Used only to bind confirmations to one identity. The API verifies every token.
    """
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return UUID(claims["sub"])
    except (IndexError, KeyError, TypeError, ValueError):
        return None


async def open_session(
    client: ThirdGearClient,
    *,
    channel: Literal["voice", "telegram"],
    external: str,
    conversation_id: str,
    intent_id: str,
    code: str | None = None,
) -> RequestContext:
    """Sign a channel user in. Raises ApiClientError (INVALID_CODE, LINK_REQUIRED, ...).

    external must come from the channel itself (Telegram sender ID, or the phone
    number the caller keyed in together with a code), never from model output.
    """
    session = await client.exchange_agent_session(
        AgentSessionRequest(external=external, code=code)
    )
    return RequestContext(
        channel=channel,
        conversation_id=conversation_id,
        intent_id=intent_id,
        bearer_token=session.access_token,
        actor_id=session.actor_id or actor_from_token(session.access_token),
    )
