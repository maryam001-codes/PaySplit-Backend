import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.notification import MarkAllReadResponse, NotificationListResponse, NotificationResponse
from app.services.notification_service import NotificationService

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


@router.get("", response_model=NotificationListResponse, summary="List in-app notifications, newest first")
def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> NotificationListResponse:
    rows, unread = NotificationService(db).list(user.id, unread_only=unread_only, limit=limit, offset=offset)
    return NotificationListResponse(
        items=[NotificationResponse.model_validate(r) for r in rows], unread_count=unread, limit=limit, offset=offset
    )


@router.post("/read-all", response_model=MarkAllReadResponse, summary="Mark every notification as read")
def mark_all_read(user: User = Depends(get_verified_user), db: Session = Depends(get_db)) -> MarkAllReadResponse:
    return MarkAllReadResponse(marked_read=NotificationService(db).mark_all_read(user.id))


@router.post("/{notification_id}/read", response_model=NotificationResponse, summary="Mark one notification as read")
def mark_read(
    notification_id: uuid.UUID, user: User = Depends(get_verified_user), db: Session = Depends(get_db)
) -> NotificationResponse:
    return NotificationResponse.model_validate(NotificationService(db).mark_read(user.id, notification_id))
