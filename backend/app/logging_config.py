from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from backend.app.config import Settings


def configure_logging(settings: Settings) -> RotatingFileHandler:
    root = logging.getLogger()
    resolved_path = str(Path(settings.log_path).resolve())
    for existing in root.handlers:
        if getattr(existing, "_rag_path", None) == resolved_path:
            existing._rag_users = getattr(existing, "_rag_users", 1) + 1  # type: ignore[attr-defined]
            return existing  # type: ignore[return-value]
    root.setLevel(logging.INFO)
    handler = RotatingFileHandler(
        settings.log_path,
        maxBytes=settings.log_max_bytes,
        backupCount=settings.log_backup_count,
        encoding="utf-8",
    )
    handler._rag_handler = True  # type: ignore[attr-defined]
    handler._rag_path = resolved_path  # type: ignore[attr-defined]
    handler._rag_users = 1  # type: ignore[attr-defined]
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    root.addHandler(handler)
    return handler


def release_logging(handler: RotatingFileHandler) -> None:
    handler._rag_users = getattr(handler, "_rag_users", 1) - 1  # type: ignore[attr-defined]
    if handler._rag_users > 0:  # type: ignore[attr-defined]
        return
    logging.getLogger().removeHandler(handler)
    handler.close()
