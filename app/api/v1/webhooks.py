import json

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.dependencies import get_email_client
from app.db.session import get_db
from app.ports.email import EmailProvider
from app.services.kyc_service import KycService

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
