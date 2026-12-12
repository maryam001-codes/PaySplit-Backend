from datetime import datetime, timezone
import logging
import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.notification import Notification

logger = logging.getLogger(__name__)


class NotificationService:
    """Creates and lists in-app notifications."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def notify(self, user_id: uuid.UUID, *, type: str, title: str, body: str) -> None:
        """Record a notification. Never raises: a notification must not undo a money movement."""
        try:
            self._db.add(Notification(user_id=user_id, type=type, title=title[:200], body=body[:1000]))
            self._db.commit()
        except SQLAlchemyError as exc:
            self._db.rollback()
            logger.warning("Notification insert failed", extra={"extra_data": {"error_type": type_name(exc)}})

    def list(self, user_id: uuid.UUID, *, unread_only: bool, limit: int, offset: int) -> tuple[list[Notification], int]:
        query = select(Notification).where(Notification.user_id == user_id)
        if unread_only:
            query = query.where(Notification.read_at.is_(None))
        unread = self._db.scalar(
            select(func.count()).select_from(Notification).where(
                Notification.user_id == user_id, Notification.read_at.is_(None)
            )
        ) or 0
        rows = self._db.scalars(
            query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).offset(offset)
        ).all()
        return list(rows), int(unread)

    def mark_read(self, user_id: uuid.UUID, notification_id: uuid.UUID) -> Notification:
        row = self._db.get(Notification, notification_id)
        # Same 404 for "missing" and "someone else's" so ids cannot be probed.
        if row is None or row.user_id != user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
        if row.read_at is None:
            row.read_at = datetime.now(timezone.utc)
            self._db.commit()
        return row

    def mark_all_read(self, user_id: uuid.UUID) -> int:
        result = self._db.execute(
            update(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
            .values(read_at=datetime.now(timezone.utc))
        )
        self._db.commit()
        return int(result.rowcount or 0)


def type_name(exc: Exception) -> str:
    return type(exc).__name__
