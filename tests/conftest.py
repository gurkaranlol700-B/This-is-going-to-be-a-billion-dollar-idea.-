"""Shared test fixtures: env vars needed before Settings() is constructed,
and a fresh, isolated SQLite file recreated before every test.
"""

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

_TEST_DB_PATH = PROJECT_ROOT / "data" / "test.db"

os.environ.setdefault("GEMINI_API_KEY", "test-gemini-key")
os.environ.setdefault("GOOGLE_CLIENT_SECRET_PATH", "client_secret.json")
os.environ.setdefault("GMAIL_TOKEN_PATH", "token.json")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TEST_DB_PATH}")
os.environ.setdefault("LOG_LEVEL", "INFO")

import pytest  # noqa: E402

from app.database.models import Base  # noqa: E402
from app.database.session import engine  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
