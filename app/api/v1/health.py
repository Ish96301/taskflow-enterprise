"""Health check endpoint."""

from fastapi import APIRouter

from app.core.config import get_settings
from app.core.database import db_manager

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check():
    """Return service health, database connectivity, and AI availability."""
    settings = get_settings()
    db_ok = db_manager.ping()
    return {
        "status": "healthy" if db_ok else "degraded",
        "app": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "database": "connected" if db_ok else "disconnected",
        "ai_enabled": settings.AI_ENABLED,
        "ai_provider": settings.AI_PROVIDER if settings.AI_ENABLED else "disabled",
    }
