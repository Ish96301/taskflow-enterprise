"""Notification Center API endpoints."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.collaboration import NotificationOut
from app.models.common import MessageResponse
from app.services.notification_service import (
    count_unread_notifications,
    list_user_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("", response_model=List[NotificationOut])
def get_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """List notifications for the authenticated user."""
    return list_user_notifications(db, str(current_user["_id"]), unread_only=unread_only, limit=limit)


@router.get("/unread-count")
def get_unread_count(
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Return unread notification count for badge display."""
    return {"unread_count": count_unread_notifications(db, str(current_user["_id"]))}


@router.post("/{notification_id}/read", response_model=MessageResponse)
def read_notification(
    notification_id: str,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Mark a single notification as read."""
    ok = mark_notification_read(db, notification_id, str(current_user["_id"]))
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    return MessageResponse(message="Notification marked as read.")


@router.post("/read-all", response_model=MessageResponse)
def read_all_notifications(
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Mark all notifications for the current user as read."""
    count = mark_all_notifications_read(db, str(current_user["_id"]))
    return MessageResponse(message=f"Marked {count} notifications as read.")
