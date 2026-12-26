from pathlib import Path

from pydantic import AnyHttpUrl, Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    app_env: str = "development"
    jwt_secret: SecretStr | None = None
    jwt_issuer: str = "thirdgear"
    jwt_audience: str = "thirdgear-api"
    voice_service_key: SecretStr | None = None
    telegram_service_key: SecretStr | None = None
    database_url: SecretStr | None = None
    direct_database_url: SecretStr | None = None
    web_origin: AnyHttpUrl = AnyHttpUrl("http://localhost:5173")
    seed_admin_email: str | None = None
    seed_admin_password: SecretStr | None = None
    # Course prices include GST; these only control how invoices show it.
    gst_rate_percent: int = Field(default=18, ge=0, le=100)
    school_gstin: str = ""
    # Reminder emails are sent only when both a host and a sender are set.
    smtp_host: str = ""
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_from: str = ""

    @field_validator("web_origin")
    @classmethod
    def validate_web_origin(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if (
            value.host == "*"
            or value.path not in (None, "/")
            or any(
                part is not None
                for part in (
                    value.username,
                    value.password,
                    value.query,
                    value.fragment,
                )
            )
        ):
            raise ValueError("WEB_ORIGIN must be a single HTTP or HTTPS origin.")
        return value

    @field_validator("database_url", "direct_database_url")
    @classmethod
    def validate_database_url(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        if value is None:
            return None
        try:
            url = make_url(value.get_secret_value())
        except (ArgumentError, ValueError):
            raise ValueError("Expected a PostgreSQL connection URL.") from None
        if url.drivername == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
            value = SecretStr(url.render_as_string(hide_password=False))
        if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
            raise ValueError("Use a postgresql+psycopg URL with a host and database.")
        if url.query.get("sslmode") not in {"require", "verify-ca", "verify-full"}:
            raise ValueError("The PostgreSQL URL must require TLS.")
        if info.field_name == "direct_database_url" and url.host.split(".")[0].endswith(
            "-pooler"
        ):
            raise ValueError("Use the direct Neon endpoint for migrations.")
        return value
