"""Voice worker entrypoint."""

import asyncio
import logging

from shared.client.api import ThirdGearClient
from shared.settings import AgentSettings
from voice.session import build_phone_greeting

logger = logging.getLogger(__name__)


async def preview_greeting(settings: AgentSettings | None = None) -> str:
    """Generate the inbound phone greeting against the configured API client."""
    cfg = settings or AgentSettings()
    async with ThirdGearClient(cfg) as client:
        greeting = await build_phone_greeting(client)
        logger.info("Prepared voice greeting (api_mode=%s).", cfg.api_mode)
        return greeting


def main() -> None:
    """CLI entrypoint for `python -m voice.main`."""
    print(asyncio.run(preview_greeting()))


if __name__ == "__main__":
    main()
