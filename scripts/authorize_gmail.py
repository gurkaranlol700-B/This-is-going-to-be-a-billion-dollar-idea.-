"""One-time interactive OAuth2 consent flow for Gmail API access.

Run this locally (it opens a browser) to mint `token.json`:

    python scripts/authorize_gmail.py

Render (or any headless deployment) can't complete an interactive OAuth
consent flow, so this script is meant to be run once on your own machine.
The resulting token is then supplied to the deployed service either as the
on-disk file (if using a persistent disk) or pasted into the GMAIL_TOKEN_JSON
environment variable.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: E402

from app.config.settings import get_settings  # noqa: E402
from app.gmail.auth import SCOPES  # noqa: E402


def main() -> None:
    settings = get_settings()
    project_root = settings.project_root

    client_secret_path = Path(settings.google_client_secret_path)
    if not client_secret_path.is_absolute():
        client_secret_path = project_root / client_secret_path

    token_path = Path(settings.gmail_token_path)
    if not token_path.is_absolute():
        token_path = project_root / token_path

    if not client_secret_path.exists():
        raise SystemExit(
            f"Client secret not found at {client_secret_path}. "
            "Download it from Google Cloud Console and point GOOGLE_CLIENT_SECRET_PATH at it."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_path), SCOPES)
    creds = flow.run_local_server(port=0)

    token_path.write_text(creds.to_json(), encoding="utf-8")
    print(f"Gmail authorization complete. Token saved to {token_path}")


if __name__ == "__main__":
    main()
