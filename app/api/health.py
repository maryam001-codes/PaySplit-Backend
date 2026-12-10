from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings

router = APIRouter(tags=["health"])


@router.get("/health", summary="Service health check")
def health_check(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Return service liveness status and environment."""
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
    }
