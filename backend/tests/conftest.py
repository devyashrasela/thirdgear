"""Shared test setup."""

from app.core.settings import Settings

# Tests build their own settings. Reading a developer's .env would hand them real
# mail credentials, and the reminder paths would then try to send email.
Settings.model_config["env_file"] = None
