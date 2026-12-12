import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.rate_limit import rate_limit
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.workers.runner import run_scheduler_once

router = APIRouter(prefix="/api/v1/internal", tags=["internal"])


@router.post("/scheduler/run", summary="Run one pay-cycle scheduler pass (for an external cron)", dependencies=[Depends(rate_limit(6, 60))])
async def run_scheduler(
    x_scheduler_token: str | None = Header(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, object]:
    """Protected by the X-Scheduler-Token header. Disabled (404) when SCHEDULER_TOKEN is empty."""
    if not settings.scheduler_token:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
    if not x_scheduler_token or not hmac.compare_digest(x_scheduler_token, settings.scheduler_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid scheduler token.")
    summary = await run_scheduler_once(db, settings)
    if summary is None:
        return {"status": "skipped_locked"}
    return {
        "status": "completed",
        "credits_processed": summary.credits_processed,
        "transfers_reconciled": summary.transfers_reconciled,
        "errors": summary.errors,
    }
