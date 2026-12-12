"""Structured JSON logging configuration for field-ops-sync-copilot."""

import json
import logging
from datetime import datetime, timezone
from typing import Any


class JsonFormatter(logging.Formatter):
    """Format log records as single-line structured JSON."""

    def format(self, record: logging.LogRecord) -> str:
        """Serialize a log record into a JSON string."""
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        event_data = getattr(record, "event_data", None)
        if isinstance(event_data, dict):
            payload.update(event_data)
        return json.dumps(payload, default=str)


def configure_logger() -> logging.Logger:
    """Create a structured JSON logger for ingestion, extraction, and audit events."""
    configured_logger = logging.getLogger("field_ops_sync_copilot")
    if not configured_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        configured_logger.addHandler(handler)
    configured_logger.setLevel(logging.INFO)
    configured_logger.propagate = False
    return configured_logger


logger = configure_logger()
