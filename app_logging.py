"""Private diagnostic logging for Youtube downloader."""

from __future__ import annotations

import logging
import os
from pathlib import Path


def _log_path() -> Path:
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return Path(root) / "Youtube downloader" / "app.log"


def _build_logger() -> logging.Logger:
    logger = logging.getLogger("youtube_downloader")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger

    try:
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(path, encoding="utf-8")
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s")
        )
        logger.addHandler(handler)
    except OSError:
        logger.addHandler(logging.NullHandler())
    return logger


LOGGER = _build_logger()
LOG_PATH = _log_path()
