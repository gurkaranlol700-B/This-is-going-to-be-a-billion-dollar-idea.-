"""FastAPI application entrypoint.

Wires up the Gmail/Gemini clients, ensures the Gmail label taxonomy exists,
starts the background polling loop on startup, and exposes health/admin
endpoints for observability that the original n8n workflow never had.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config.label_config import load_label_taxonomy
from app.config.settings import get_settings
from app.database.session import init_db
from app.gemini.client import GeminiClient
from app.gmail.auth import get_gmail_service
from app.gmail.client import GmailClient
from app.gmail.labels import LabelManager
from app.routers import admin, health
from app.services.email_processor import EmailProcessor
from app.services.poller import Poller
from app.utils.logging_config import configure_logging

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    init_db()

    taxonomy = load_label_taxonomy()
    gmail_service = get_gmail_service()
    gmail_client = GmailClient(gmail_service)

    label_manager = LabelManager(gmail_service, taxonomy, processed_label_name=settings.processed_label_name)
    label_manager.ensure_labels()

    gemini_client = GeminiClient()
    processor = EmailProcessor(gmail_client, gemini_client, label_manager, taxonomy, settings)
    poller = Poller(processor, settings)

    app.state.email_processor = processor
    app.state.poller = poller

    poller.start()
    logger.info("Email agent started")

    yield

    await poller.stop()
    logger.info("Email agent stopped")


app = FastAPI(title="AI Email Agent", version="1.0.0", lifespan=lifespan)
app.include_router(health.router)
app.include_router(admin.router)
