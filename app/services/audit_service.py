import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.logging import redact_sensitive
from app.models.transfer import AuditLog


class AuditService:
    """Writes immutable, PII-scrubbed audit log records for sensitive actions."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def log(
        self,
        *,
        action: str,
        resource_type: str,
        actor_user_id: uuid.UUID | None = None,
        resource_id: uuid.UUID | None = None,
        ip_address: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_address=ip_address,
            details_json=redact_sensitive(details) if details else None,
        )
        self._db.add(entry)
        self._db.flush()
        return entry
