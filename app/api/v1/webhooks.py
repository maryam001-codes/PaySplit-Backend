import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client, get_payment_client
from app.db.session import get_db
from app.ports.email import EmailProvider
from app.ports.payment import PaymentProvider
from app.services.kyc_service import KycService
from app.services.payin_service import PayInService

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


@router.post("/kyc/dojah")
async def dojah_kyc_webhook(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    email_provider: EmailProvider = Depends(get_email_client),
) -> dict[str, str]:
    raw_body = await request.body()
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc

    svc = KycService(db, settings, email_provider)
    return await svc.handle_dojah_webhook(
        headers=dict(request.headers),
        raw_body=raw_body,
        payload=payload,
    )


@router.post("/payments/{provider}")
async def payment_webhook(
    provider: str,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    payment_provider: PaymentProvider = Depends(get_payment_client),
    email_provider: EmailProvider = Depends(get_email_client),
) -> dict[str, Any]:
    raw_body = await request.body()
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc

    svc = PayInService(db, settings, payment_provider, email_provider)
    return await svc.handle_payment_webhook(
        provider_name=provider,
        headers=dict(request.headers),
        raw_body=raw_body,
        payload=payload,
    )
