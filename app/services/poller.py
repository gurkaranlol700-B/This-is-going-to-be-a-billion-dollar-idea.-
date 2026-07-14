"""Background asyncio polling loop that repeatedly drives the EmailProcessor.

Runs the synchronous Gmail/Gemini calls in a worker thread via
`asyncio.to_thread` so the polling cadence never blocks FastAPI's event loop
or the health/admin endpoints.
"""

import asyncio
import logging

from app.config.settings import Settings
from app.services.email_processor import EmailProcessor

logger = logging.getLogger(__name__)


class Poller:
    def __init__(self, processor: EmailProcessor, settings: Settings):
        self._processor = processor
        self._settings = settings
        self._task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()

    async def _loop(self) -> None:
        logger.info("Starting Gmail poller (interval=%ss)", self._settings.poll_interval_seconds)
        while not self._stop_event.is_set():
            try:
                count = await asyncio.to_thread(self._processor.run_once)
                if count:
                    logger.info("Poll cycle processed %d new email(s)", count)
            except Exception:
                logger.exception("Unhandled error in poll cycle")

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._settings.poll_interval_seconds)
            except TimeoutError:
                pass

    def start(self) -> None:
        if self._task is None:
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            await self._task
            self._task = None
