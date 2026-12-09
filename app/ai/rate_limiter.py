"""Per-user hourly AI usage rate limiter backed by MongoDB."""

from datetime import timedelta

from fastapi import HTTPException, status
from pymongo.database import Database

from app.core.config import get_settings
from app.models.common import utcnow


def get_usage_stats(db: Database, user_id: str) -> dict:
    """Return current user's hourly AI usage count and remaining quota."""
    settings = get_settings()
    one_hour_ago = utcnow() - timedelta(hours=1)
    used = db.ai_usage_logs.count_documents(
        {"user_id": str(user_id), "created_at": {"$gte": one_hour_ago}}
    )
    limit = settings.AI_MAX_REQUESTS_PER_USER_PER_HOUR
    return {
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
    }


def check_and_record_ai_usage(db: Database, user_id: str, feature: str) -> None:
    """Enforce per-user hourly AI usage limit and log the request."""
    stats = get_usage_stats(db, user_id)
    if stats["remaining"] <= 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"AI hourly usage limit ({stats['limit']} requests/hour) reached. Please try again later.",
        )
    db.ai_usage_logs.insert_one(
        {
            "user_id": str(user_id),
            "feature": feature,
            "created_at": utcnow(),
        }
    )
