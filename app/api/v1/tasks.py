"""Task Management API endpoints with Kanban support and RBAC."""

from datetime import datetime, timezone
from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.core.security import UserRole, get_current_user, require_roles
from app.models.common import MessageResponse, parse_object_id, serialize_doc, utcnow
from app.models.task import TaskCreate, TaskOut, TaskPriority, TaskStatus, TaskUpdate
from app.services.activity_service import log_activity
from app.services.notification_service import create_notification

router = APIRouter(prefix="/tasks", tags=["Tasks"])


def _is_overdue(doc: dict) -> bool:
    if doc.get("status") == TaskStatus.DONE.value:
        return False
    due = doc.get("due_date")
    if not due:
        return False
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due < datetime.now(timezone.utc)


def _enrich_task(doc: dict, project_map: dict, user_map: dict) -> TaskOut:
    data = serialize_doc(doc)
    data["project_name"] = project_map.get(data.get("project_id"))
    data["assignee_name"] = user_map.get(data.get("assignee_id"))
    data["is_overdue"] = _is_overdue(doc)
    return TaskOut(**data)


def _user_accessible_project_ids(user: dict, db: Database) -> Optional[List[str]]:
    if user["role"] == UserRole.SUPER_ADMIN.value:
        return None
    uid = str(user["_id"])
    projects = db.projects.find({"$or": [{"manager_id": uid}, {"member_ids": uid}]}, {"_id": 1})
    return [str(p["_id"]) for p in projects]


@router.get("", response_model=List[TaskOut])
def list_tasks(
    project_id: Optional[str] = Query(default=None),
    assignee_id: Optional[str] = Query(default=None),
    status_filter: Optional[TaskStatus] = Query(default=None, alias="status"),
    priority: Optional[TaskPriority] = Query(default=None),
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """List tasks filtered by project, assignee, status, or priority within user's RBAC scope."""
    query: dict = {}
    accessible_pids = _user_accessible_project_ids(current_user, db)
    if accessible_pids is not None:
        if project_id:
            if project_id not in accessible_pids:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this project's tasks.")
            query["project_id"] = project_id
        else:
            query["$or"] = [
                {"project_id": {"$in": accessible_pids}},
                {"assignee_id": str(current_user["_id"])},
            ]
    elif project_id:
        query["project_id"] = project_id

    if assignee_id:
        query["assignee_id"] = assignee_id
    if status_filter:
        query["status"] = status_filter.value
    if priority:
        query["priority"] = priority.value

    project_map = {str(p["_id"]): p["name"] for p in db.projects.find({}, {"name": 1})}
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    tasks = list(db.tasks.find(query).sort("created_at", -1))
    return [_enrich_task(t, project_map, user_map) for t in tasks]


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Create a new task inside a project (Super Admin or Project Manager)."""
    proj_oid = parse_object_id(payload.project_id, "project_id")
    project = db.projects.find_one({"_id": proj_oid})
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    if current_user["role"] == UserRole.PROJECT_MANAGER.value:
        uid = str(current_user["_id"])
        if project.get("manager_id") != uid and uid not in project.get("member_ids", []):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not manage this project.")

    if current_user["role"] == UserRole.SUPER_ADMIN.value and payload.assignee_id:
        assignee_user = db.users.find_one({"_id": parse_object_id(payload.assignee_id, "assignee_id")})
        if assignee_user and assignee_user.get("role") == UserRole.EMPLOYEE.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super Admin cannot assign tasks directly to Employees. Assign the project to a Manager instead.",
            )

    if payload.assignee_id:
        assignee_oid = parse_object_id(payload.assignee_id, "assignee_id")
        if not db.users.find_one({"_id": assignee_oid}):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignee user not found.")

    subtasks = []
    for st in payload.subtasks:
        st_dict = st.model_dump()
        st_dict["id"] = st_dict.get("id") or str(ObjectId())
        subtasks.append(st_dict)

    now = utcnow()
    doc = {
        "title": payload.title.strip(),
        "description": payload.description,
        "project_id": payload.project_id,
        "assignee_id": payload.assignee_id,
        "created_by": str(current_user["_id"]),
        "status": payload.status.value,
        "priority": payload.priority.value,
        "due_date": payload.due_date,
        "subtasks": subtasks,
        "tags": payload.tags,
        "created_at": now,
        "updated_at": now,
    }
    res = db.tasks.insert_one(doc)
    doc["_id"] = res.inserted_id
    tid = str(res.inserted_id)

    log_activity(db, current_user, "task_created", "task", tid, f"Created task '{doc['title']}'.")
    if payload.assignee_id:
        db.projects.update_one({"_id": proj_oid}, {"$addToSet": {"member_ids": payload.assignee_id}})
        if payload.assignee_id != str(current_user["_id"]):
            create_notification(
                db,
                payload.assignee_id,
                "New Task Assigned",
                f"{current_user['full_name']} assigned you '{doc['title']}'.",
                category="task",
                entity_type="task",
                entity_id=tid,
            )

    notify_ids = list(set(project.get("member_ids", []) + ([payload.assignee_id] if payload.assignee_id else [])))
    realtime_manager.emit_sync(notify_ids, "task_assigned", {"task_id": tid, "project_id": payload.project_id})

    project_map = {str(project["_id"]): project["name"]}
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    return _enrich_task(doc, project_map, user_map)


@router.get("/{task_id}", response_model=TaskOut)
def get_task(
    task_id: str,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Get a single task by ID."""
    oid = parse_object_id(task_id, "task_id")
    task = db.tasks.find_one({"_id": oid})
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")

    accessible_pids = _user_accessible_project_ids(current_user, db)
    if accessible_pids is not None:
        if task.get("project_id") not in accessible_pids and task.get("assignee_id") != str(current_user["_id"]):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this task.")

    project_map = {str(p["_id"]): p["name"] for p in db.projects.find({}, {"name": 1})}
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    return _enrich_task(task, project_map, user_map)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: str,
    payload: TaskUpdate,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Update a task. Employees can update status/subtasks on their assigned tasks; PMs/Admins can edit all fields."""
    oid = parse_object_id(task_id, "task_id")
    task = db.tasks.find_one({"_id": oid})
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")

    uid = str(current_user["_id"])
    role = current_user["role"]
    updates = payload.model_dump(exclude_unset=True)

    if role == UserRole.SUPER_ADMIN.value and payload.assignee_id:
        assignee_user = db.users.find_one({"_id": parse_object_id(payload.assignee_id, "assignee_id")})
        if assignee_user and assignee_user.get("role") == UserRole.EMPLOYEE.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super Admin cannot assign tasks directly to Employees. Assign the project to a Manager instead.",
            )

    if role == UserRole.EMPLOYEE.value:
        if task.get("assignee_id") != uid:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Employees can only update tasks assigned to them.")
        allowed_emp_fields = {"status", "subtasks"}
        disallowed = set(updates.keys()) - allowed_emp_fields
        if disallowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Employees can only update status and subtasks (cannot modify {', '.join(sorted(disallowed))}).",
            )
    elif role == UserRole.PROJECT_MANAGER.value:
        proj = db.projects.find_one({"_id": parse_object_id(task["project_id"], "project_id")})
        if proj and proj.get("manager_id") != uid and uid not in proj.get("member_ids", []):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this project's tasks.")

    if "status" in updates and updates["status"] is not None:
        updates["status"] = updates["status"].value
    if "priority" in updates and updates["priority"] is not None:
        updates["priority"] = updates["priority"].value
    if "subtasks" in updates and updates["subtasks"] is not None:
        normalized = []
        for st in updates["subtasks"]:
            st["id"] = st.get("id") or str(ObjectId())
            normalized.append(st)
        updates["subtasks"] = normalized

    updates["updated_at"] = utcnow()
    db.tasks.update_one({"_id": oid}, {"$set": updates})
    updated = db.tasks.find_one({"_id": oid})

    log_activity(db, current_user, "task_updated", "task", task_id, f"Updated task '{updated['title']}' (status: {updated['status']}).")
    if payload.assignee_id:
        db.projects.update_one(
            {"_id": parse_object_id(updated["project_id"], "project_id")},
            {"$addToSet": {"member_ids": payload.assignee_id}},
        )
        if payload.assignee_id != task.get("assignee_id") and payload.assignee_id != uid:
            create_notification(
                db,
                payload.assignee_id,
                "Task Assigned",
                f"{current_user['full_name']} assigned you '{updated['title']}'.",
                category="task",
                entity_type="task",
                entity_id=task_id,
            )

    proj_doc = db.projects.find_one({"_id": parse_object_id(updated["project_id"], "project_id")})
    super_admins = [str(u["_id"]) for u in db.users.find({"role": UserRole.SUPER_ADMIN.value, "status": "active"}, {"_id": 1})]
    notify_ids = list(
        set(
            (proj_doc.get("member_ids", []) if proj_doc else [])
            + ([proj_doc.get("manager_id")] if proj_doc and proj_doc.get("manager_id") else [])
            + ([updated.get("assignee_id")] if updated.get("assignee_id") else [])
            + super_admins
        )
    )
    realtime_manager.emit_sync(notify_ids, "task_updated", {"task_id": task_id, "project_id": updated["project_id"]})

    project_map = {str(p["_id"]): p["name"] for p in db.projects.find({}, {"name": 1})}
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    return _enrich_task(updated, project_map, user_map)


@router.delete("/{task_id}", response_model=MessageResponse)
def delete_task(
    task_id: str,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Delete a task (Super Admin or Project Manager)."""
    oid = parse_object_id(task_id, "task_id")
    task = db.tasks.find_one({"_id": oid})
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    db.comments.delete_many({"task_id": task_id})
    db.tasks.delete_one({"_id": oid})
    log_activity(db, current_user, "task_deleted", "task", task_id, f"Deleted task '{task['title']}'.")
    return MessageResponse(message="Task deleted successfully.")
