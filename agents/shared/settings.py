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
    groq_model: str = "llama-3.3-70b-versatile"
    telegram_bot_token: SecretStr = Field(default=SecretStr(""))
