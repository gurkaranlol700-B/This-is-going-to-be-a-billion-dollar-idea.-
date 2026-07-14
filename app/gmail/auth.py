"""Gmail OAuth2 credential loading, refreshing, and service construction."""

import json
import logging
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build

from app.config.settings import get_settings

logger = logging.getLogger(__name__)

# gmail.modify covers reading, labeling, and marking as read; gmail.send is
# needed on top of that for sending replies.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
]


def _resolve_path(path_str: str) -> Path:
    path = Path(path_str)
    return path if path.is_absolute() else get_settings().project_root / path


def load_credentials() -> Credentials:
    """Load cached OAuth2 credentials, refreshing them if expired.

    `GMAIL_TOKEN_JSON` (raw token contents) takes precedence over the on-disk
    token file, so a deployment with no writable/persistent disk can supply
    the token purely via an environment variable/secret.
    """
    settings = get_settings()

    if settings.gmail_token_json:
        creds = Credentials.from_authorized_user_info(json.loads(settings.gmail_token_json), SCOPES)
    else:
        token_path = _resolve_path(settings.gmail_token_path)
        if not token_path.exists():
            raise FileNotFoundError(
                f"No Gmail token found at {token_path}. Run `python scripts/authorize_gmail.py` first."
            )
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if creds.expired and creds.refresh_token:
        logger.info("Refreshing expired Gmail OAuth token")
        creds.refresh(Request())
        if not settings.gmail_token_json:
            _resolve_path(settings.gmail_token_path).write_text(creds.to_json(), encoding="utf-8")

    return creds


def get_gmail_service() -> Resource:
    """Build an authenticated Gmail API client."""
    return build("gmail", "v1", credentials=load_credentials(), cache_discovery=False)
