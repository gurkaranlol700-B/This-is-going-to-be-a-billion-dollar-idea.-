"""Application configuration, loaded from environment variables / .env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Gmail OAuth2
    google_client_secret_path: str = "client_secret.json"
    gmail_token_path: str = "token.json"
    gmail_token_json: str | None = None

    # Gemini
    gemini_api_key: str
    gemini_model: str = "gemini-flash-lite-latest"
    gemini_temperature: float = 0.4
    gemini_max_output_tokens: int = 1024

    # Agent behavior
    poll_interval_seconds: int = 60
    max_retries: int = 3
    thread_history_messages: int = 5
    # How far back the poll query looks for unhandled inbox mail. Bounds a
    # fresh-database scan and lets the agent still catch a recent email even if
    # it was read before the agent got to it.
    process_window_days: int = 2
    # Give up on an email after this many failed processing attempts, so a
    # permanently-problematic message can't be retried forever (and burn quota).
    max_processing_attempts: int = 5

    # Database
    database_url: str = "sqlite:///data/app.db"

    # Logging
    log_level: str = "INFO"
    log_dir: str = "app/logs"

    # Reply
    email_signature: str = ""

    # Label taxonomy config file, relative to project root
    labels_config_path: str = "app/config/labels.json"

    # Hidden Gmail label stamped on every processed message. This is the
    # restart-proof dedup marker: the poll query excludes anything already
    # carrying it, so even if the local database is wiped (e.g. on ephemeral
    # free-tier hosting) the agent never re-labels or double-replies.
    processed_label_name: str = "AI-Processed"

    @property
    def project_root(self) -> Path:
        return Path(__file__).resolve().parents[2]


@lru_cache
def get_settings() -> Settings:
    return Settings()
