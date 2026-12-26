"""Configuration settings for ThirdGear AI workers."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_CONTRACTS_DIR = Path(__file__).resolve().parents[2] / "contracts" / "examples"


class AgentSettings(BaseSettings):
    """Runtime settings for shared client and worker processes."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    api_base_url: str = "http://localhost:8000/api/v1"
    api_mode: Literal["http", "mock"] = "mock"
    agent_service_key: SecretStr = Field(default=SecretStr(""))
    contracts_dir: Path = _DEFAULT_CONTRACTS_DIR
    request_timeout_seconds: float = 10.0

    groq_api_keys: SecretStr = Field(default=SecretStr(""))
    groq_model: str = "openai/gpt-oss-120b"
    telegram_bot_token: SecretStr = Field(default=SecretStr(""))

    # Voice worker only. voice_service_key wins over agent_service_key, so one local
    # .env can serve both the voice worker and the Telegram bot.
    voice_service_key: SecretStr = Field(default=SecretStr(""))
    deepgram_api_key: SecretStr = Field(default=SecretStr(""))
    deepgram_model: str = "flux-general-multi-v1.5"
    cartesia_api_key: SecretStr = Field(default=SecretStr(""))
    cartesia_model: str = "sonic-3.6"
    cartesia_voice_id: str = "a81fccdc-5595-4dfc-ae76-4de6a515b8a2"
    voice_default_language: Literal["mix", "hi", "mr", "en"] = "mix"
    voice_max_call_seconds: int = Field(default=360, ge=60, le=1800)
    voice_idle_seconds: float = Field(default=12.0, ge=5, le=60)

    def for_voice(self) -> "AgentSettings":
        """Copy whose API credential is the voice channel's service key."""
        if not self.voice_service_key.get_secret_value():
            return self
        return self.model_copy(update={"agent_service_key": self.voice_service_key})
