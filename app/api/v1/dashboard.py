from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import get_verified_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.reporting import DashboardResponse
from app.services.statement_service import StatementService

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardResponse)
def get_dashboard(
    user: User = Depends(get_verified_user),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    return StatementService(db).get_dashboard(user)
