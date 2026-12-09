"""Notification service for user alerts and notification center."""

from typing import Any, Dict, List, Optional

from bson import ObjectId
from pymongo import DESCENDING
from pymongo.database import Database

from app.models.common import parse_object_id, serialize_doc, utcnow


def create_notification(
    db: Database,
    user_id: str,
    title: str,
    message: str,
    category: str = "system",
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
) -> None:
    """Create a notification for a specific user."""
    if not user_id or not ObjectId.is_valid(str(user_id)):
        return
    doc = {
        "user_id": str(user_id),
        "title": title,
        "message": message,
        "category": category,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "is_read": False,
        "created_at": utcnow(),
    }
    db.notifications.insert_one(doc)


def list_user_notifications(
    db: Database,
    user_id: str,
    unread_only: bool = False,
    limit: int = 30,
) -> List[Dict[str, Any]]:
    """List notifications belonging to the given user."""
    query: Dict[str, Any] = {"user_id": str(user_id)}
    if unread_only:
        query["is_read"] = False
    cursor = db.notifications.find(query).sort("created_at", DESCENDING).limit(limit)
    return [serialize_doc(doc) for doc in cursor]


def count_unread_notifications(db: Database, user_id: str) -> int:
    """Return unread notification count for a user."""
    return db.notifications.count_documents({"user_id": str(user_id), "is_read": False})


def mark_notification_read(db: Database, notification_id: str, user_id: str) -> bool:
    """Mark a single notification as read if owned by the user."""
    oid = parse_object_id(notification_id, "notification_id")
    res = db.notifications.update_one(
        {"_id": oid, "user_id": str(user_id)},
        {"$set": {"is_read": True}},
    )
    return res.matched_count > 0


def mark_all_notifications_read(db: Database, user_id: str) -> int:
    """Mark all unread notifications for a user as read."""
    res = db.notifications.update_many(
        {"user_id": str(user_id), "is_read": False},
        {"$set": {"is_read": True}},
    )
    return res.modified_count
