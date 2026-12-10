import json
import logging
from datetime import datetime, timezone
from typing import Any

REDACTED = "[REDACTED]"
SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "secret",
        "secret_key",
        "token",
        "access_token",
        "refresh_token",
        "authorization",
        "api_key",
        "hepaid_secret_key",
        "hepaid_webhook_secret",
        "dojah_secret_key",
        "dojah_webhook_secret",
        "resend_api_key",
        "jwt_secret_key",
        "bvn",
        "nin",
        "id_number",
    }
)


def redact_sensitive(data: Any) -> Any:
    """Recursively mask sensitive keys in dicts and lists before logging."""
    if isinstance(data, dict):
        return {
            k: (REDACTED if k.lower() in SENSITIVE_KEYS else redact_sensitive(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact_sensitive(item) for item in data]
    return data


class JsonFormatter(logging.Formatter):
    """Structured JSON log formatter with sensitive-field redaction."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_data", None)
        if isinstance(extra, dict):
            payload["data"] = redact_sensitive(extra)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Configure root logger with structured JSON output."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
