import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_verified_user
from app.db.session import get_db
from app.models.enums import SplitRuleStatus
from app.models.user import User
from app.schemas.rule import (
    SplitPreviewRequest,
    SplitPreviewResponse,
    SplitRuleCreateRequest,
    SplitRuleResponse,
    SplitRuleUpdateRequest,
)
from app.services.rule_service import SplitRuleService

router = APIRouter(prefix="/api/v1/split-rules", tags=["split-rules"])


def _client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def _rule_service(db: Session = Depends(get_db)) -> SplitRuleService:
    return SplitRuleService(db)


@router.post("", response_model=SplitRuleResponse, status_code=status.HTTP_201_CREATED)
def create_rule(
    payload: SplitRuleCreateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> SplitRuleResponse:
    return svc.create_rule(user, payload, ip_address=_client_ip(request))


@router.get("", response_model=list[SplitRuleResponse])
def list_rules(
    status_filter: SplitRuleStatus | None = None,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> list[SplitRuleResponse]:
    return svc.list_rules(user, status_filter=status_filter)


@router.post("/preview", response_model=SplitPreviewResponse)
def preview_split(
    payload: SplitPreviewRequest,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> SplitPreviewResponse:
    return svc.preview_split(user, payload.salary_amount_kobo)


@router.get("/{rule_id}", response_model=SplitRuleResponse)
def get_rule(
    rule_id: uuid.UUID,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> SplitRuleResponse:
    return svc.get_rule(user, rule_id)


@router.patch("/{rule_id}", response_model=SplitRuleResponse)
def update_rule(
    rule_id: uuid.UUID,
    payload: SplitRuleUpdateRequest,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> SplitRuleResponse:
    return svc.update_rule(user, rule_id, payload, ip_address=_client_ip(request))


@router.post("/{rule_id}/activate", response_model=SplitRuleResponse)
def activate_rule(
    rule_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> SplitRuleResponse:
    return svc.activate_rule(user, rule_id, ip_address=_client_ip(request))


@router.post("/{rule_id}/pause", response_model=SplitRuleResponse)
def pause_rule(
    rule_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> SplitRuleResponse:
    return svc.pause_rule(user, rule_id, ip_address=_client_ip(request))


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(
    rule_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_verified_user),
    svc: SplitRuleService = Depends(_rule_service),
) -> Response:
    svc.delete_rule(user, rule_id, ip_address=_client_ip(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
