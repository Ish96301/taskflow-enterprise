"""Activity logging service for auditability across entities."""

from typing import Any, Dict, List, Optional

from bson import ObjectId
from pymongo import DESCENDING
from pymongo.database import Database

from app.models.common import serialize_doc, utcnow


def log_activity(
    db: Database,
    actor: Dict[str, Any],
    action: str,
    entity_type: str,
    entity_id: str,
    details: str = "",
) -> None:
    """Record an activity log entry in MongoDB."""
    doc = {
        "actor_id": str(actor["_id"]),
        "actor_name": actor.get("full_name", "System"),
        "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "details": details,
        "created_at": utcnow(),
    }
    db.activity_logs.insert_one(doc)


def list_activity_logs(
    db: Database,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    limit: int = 50,
) -> List[Dict[str, Any]]:
    """Retrieve recent activity logs optionally filtered by entity."""
    query: Dict[str, Any] = {}
    if entity_type:
        query["entity_type"] = entity_type
    if entity_id:
        query["entity_id"] = entity_id
    cursor = db.activity_logs.find(query).sort("created_at", DESCENDING).limit(limit)
    return [serialize_doc(doc) for doc in cursor]
