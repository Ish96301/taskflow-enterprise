"""Task Comments and Activity Log API endpoints."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo import DESCENDING
from pymongo.database import Database

from app.core.database import get_db
from app.core.security import UserRole, get_current_user
from app.models.collaboration import ActivityLogOut, CommentCreate, CommentOut
from app.models.common import parse_object_id, serialize_doc, utcnow
from app.services.activity_service import list_activity_logs, log_activity
from app.services.notification_service import create_notification

router = APIRouter(tags=["Comments & Activity"])


def _verify_task_access(task_id: str, user: dict, db: Database) -> dict:
    oid = parse_object_id(task_id, "task_id")
    task = db.tasks.find_one({"_id": oid})
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    if user["role"] == UserRole.SUPER_ADMIN.value:
        return task
    uid = str(user["_id"])
    if task.get("assignee_id") == uid:
        return task
    proj = db.projects.find_one({"_id": parse_object_id(task["project_id"], "project_id")})
    if proj and (proj.get("manager_id") == uid or uid in proj.get("member_ids", [])):
        return task
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this task.")


@router.get("/tasks/{task_id}/comments", response_model=List[CommentOut])
def list_task_comments(
    task_id: str,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """List comments on a task."""
    _verify_task_access(task_id, current_user, db)
    comments = list(db.comments.find({"task_id": task_id}).sort("created_at", DESCENDING))
    return [CommentOut(**serialize_doc(c)) for c in comments]


@router.post("/tasks/{task_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
def add_task_comment(
    task_id: str,
    payload: CommentCreate,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Add a comment to a task and notify the assignee/creator."""
    task = _verify_task_access(task_id, current_user, db)
    now = utcnow()
    doc = {
        "task_id": task_id,
        "author_id": str(current_user["_id"]),
        "author_name": current_user["full_name"],
        "author_role": current_user["role"],
        "content": payload.content.strip(),
        "created_at": now,
    }
    res = db.comments.insert_one(doc)
    doc["_id"] = res.inserted_id
    log_activity(db, current_user, "comment_added", "task", task_id, f"Commented on '{task['title']}'.")

    uid = str(current_user["_id"])
    for recipient_id in {task.get("assignee_id"), task.get("created_by")}:
        if recipient_id and recipient_id != uid:
            create_notification(
                db,
                recipient_id,
                "New Comment",
                f"{current_user['full_name']} commented on '{task['title']}'.",
                category="comment",
                entity_type="task",
                entity_id=task_id,
            )

    return CommentOut(**serialize_doc(doc))


@router.get("/activity-logs", response_model=List[ActivityLogOut])
def get_activity_logs(
    entity_type: Optional[str] = Query(default=None),
    entity_id: Optional[str] = Query(default=None),
    limit: int = Query(default=40, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Retrieve recent activity logs (Super Admin sees all; others see task/project logs they can access)."""
    if current_user["role"] == UserRole.EMPLOYEE.value and not entity_id:
        # Employees see their own actions + assigned task logs
        uid = str(current_user["_id"])
        cursor = db.activity_logs.find({"actor_id": uid}).sort("created_at", -1).limit(limit)
        return [ActivityLogOut(**serialize_doc(doc)) for doc in cursor]
    return [ActivityLogOut(**log) for log in list_activity_logs(db, entity_type=entity_type, entity_id=entity_id, limit=limit)]
