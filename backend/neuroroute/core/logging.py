import json
import logging
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    """Emit known event names. Free-form messages and tracebacks may contain input."""

    events = {
        "application_started",
        "application_stopped",
        "unhandled_error",
        "mcp_database_invalid_config",
        "mcp_database_ca_failed",
        "mcp_database_tls_failed",
        "mcp_database_read_only_failed",
        "mcp_database_role_failed",
        "mcp_database_rls_failed",
        "mcp_database_pool_not_ready",
    }

    def format(self, record: logging.LogRecord) -> str:
        event = getattr(record, "event", None)
        return json.dumps({
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
            "level": record.levelname,
            "event": event if event in self.events else "server_log",
        })


def logging_config(level: str) -> dict:
    stream = {"handlers": ["console"], "level": level, "propagate": False}
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": JsonFormatter}},
        "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
        "loggers": {name: stream for name in ("neuroroute", "uvicorn", "python_multipart", "psycopg.pool")},
    }
