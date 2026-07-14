"""Central logging setup: console + rotating per-level file handlers."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config.settings import get_settings

_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_MAX_BYTES = 2_000_000
_BACKUP_COUNT = 5


def configure_logging() -> None:
    settings = get_settings()

    log_dir = Path(settings.log_dir)
    if not log_dir.is_absolute():
        log_dir = settings.project_root / log_dir
    log_dir.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(settings.log_level.upper())
    root.handlers.clear()

    formatter = logging.Formatter(_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)

    level_files = [("app.log", logging.INFO), ("error.log", logging.ERROR)]
    if settings.log_level.upper() == "DEBUG":
        level_files.append(("debug.log", logging.DEBUG))

    for filename, level in level_files:
        handler = RotatingFileHandler(
            log_dir / filename, maxBytes=_MAX_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8"
        )
        handler.setLevel(level)
        handler.setFormatter(formatter)
        root.addHandler(handler)
