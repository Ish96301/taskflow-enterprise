"""Project Management API endpoints with RBAC."""

from typing import List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.core.database import get_db
from app.core.realtime import realtime_manager
from app.core.security import UserRole, get_current_user, require_roles
from app.models.common import MessageResponse, parse_object_id, serialize_doc, utcnow
from app.models.project import ProjectCreate, ProjectOut, ProjectStatus, ProjectUpdate
from app.services.activity_service import log_activity
from app.services.notification_service import create_notification

router = APIRouter(prefix="/projects", tags=["Projects"])


def _can_access_project(user: dict, project: dict, db: Database | None = None) -> bool:
    if user["role"] == UserRole.SUPER_ADMIN.value:
        return True
    uid = str(user["_id"])
    if project.get("manager_id") == uid or uid in project.get("member_ids", []):
        return True
    if db is not None:
        return db.tasks.count_documents({"project_id": str(project["_id"]), "assignee_id": uid}) > 0
    return False


def _super_admin_ids(db: Database) -> List[str]:
    return [str(u["_id"]) for u in db.users.find({"role": UserRole.SUPER_ADMIN.value, "status": "active"}, {"_id": 1})]


def _enrich_project(doc: dict, user_map: dict, dept_map: dict, db: Database) -> ProjectOut:
    data = serialize_doc(doc)
    pid = data["id"]
    total_tasks = db.tasks.count_documents({"project_id": pid})
    done_tasks = db.tasks.count_documents({"project_id": pid, "status": "done"})
    data["task_count"] = total_tasks
    data["completed_task_count"] = done_tasks
    data["progress_percent"] = round((done_tasks / total_tasks) * 100, 1) if total_tasks > 0 else 0.0
    data["manager_name"] = user_map.get(data.get("manager_id"))
    data["department_name"] = dept_map.get(data.get("department_id"))
    return ProjectOut(**data)


@router.get("", response_model=List[ProjectOut])
def list_projects(
    status_filter: Optional[ProjectStatus] = Query(default=None, alias="status"),
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """List projects visible to the current user based on role."""
    query: dict = {}
    if status_filter:
        query["status"] = status_filter.value
    if current_user["role"] != UserRole.SUPER_ADMIN.value:
        uid = str(current_user["_id"])
        assigned_pids = list({t["project_id"] for t in db.tasks.find({"assignee_id": uid}, {"project_id": 1})})
        or_clauses: List[dict] = [{"manager_id": uid}, {"member_ids": uid}]
        if assigned_pids:
            from bson import ObjectId as _ObjId
            valid_oids = [_ObjId(pid) for pid in assigned_pids if _ObjId.is_valid(pid)]
            if valid_oids:
                or_clauses.append({"_id": {"$in": valid_oids}})
        query["$or"] = or_clauses

    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    projects = list(db.projects.find(query).sort("created_at", -1))
    return [_enrich_project(p, user_map, dept_map, db) for p in projects]


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Create a new project. Super Admin assigns only to a Project Manager (never directly to Employees)."""
    is_super_admin = current_user["role"] == UserRole.SUPER_ADMIN.value
    manager_id = payload.manager_id or (None if is_super_admin else str(current_user["_id"]))

    if manager_id:
        mgr_oid = parse_object_id(manager_id, "manager_id")
        mgr_user = db.users.find_one({"_id": mgr_oid})
        if not mgr_user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assigned manager not found.")
        if is_super_admin and mgr_user.get("role") != UserRole.PROJECT_MANAGER.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Super Admin must assign projects to a Project Manager.",
            )

    if is_super_admin:
        # Super Admin cannot directly assign projects to Employees
        non_manager_members = [m for m in payload.member_ids if m != manager_id]
        if non_manager_members:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Super Admin cannot assign projects directly to Employees; assign the project to a Manager.",
            )
        member_ids = [manager_id] if manager_id else []
    else:
        member_ids = list(dict.fromkeys(([manager_id] if manager_id else []) + payload.member_ids))

    if payload.department_id:
        parse_object_id(payload.department_id, "department_id")
    milestones = []
    for m in payload.milestones:
        m_dict = m.model_dump()
        m_dict["id"] = m_dict.get("id") or str(ObjectId())
        milestones.append(m_dict)

    now = utcnow()
    doc = {
        "name": payload.name.strip(),
        "description": payload.description,
        "status": payload.status.value,
        "department_id": payload.department_id,
        "manager_id": manager_id,
        "member_ids": member_ids,
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "milestones": milestones,
        "created_at": now,
        "updated_at": now,
    }
    res = db.projects.insert_one(doc)
    doc["_id"] = res.inserted_id
    pid = str(res.inserted_id)

    log_activity(db, current_user, "project_created", "project", pid, f"Created project '{doc['name']}'.")
    for mid in member_ids:
        if mid != str(current_user["_id"]):
            create_notification(
                db,
                mid,
                "Project Assigned",
                f"{current_user['full_name']} assigned you to project '{doc['name']}'.",
                category="project",
                entity_type="project",
                entity_id=pid,
            )

    realtime_manager.emit_sync(
        member_ids + _super_admin_ids(db),
        "project_assigned",
        {"project_id": pid, "name": doc["name"], "manager_id": manager_id},
    )

    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    return _enrich_project(doc, user_map, dept_map, db)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    project_id: str,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Get a single project if authorized."""
    oid = parse_object_id(project_id, "project_id")
    project = db.projects.find_one({"_id": oid})
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if not _can_access_project(current_user, project, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this project.")

    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    return _enrich_project(project, user_map, dept_map, db)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: str,
    payload: ProjectUpdate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Update a project (Super Admin or the project's Manager)."""
    oid = parse_object_id(project_id, "project_id")
    project = db.projects.find_one({"_id": oid})
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if current_user["role"] != UserRole.SUPER_ADMIN.value and project.get("manager_id") != str(current_user["_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project manager or Super Admin can update this project.")

    updates = payload.model_dump(exclude_unset=True)
    if current_user["role"] == UserRole.SUPER_ADMIN.value:
        if "manager_id" in updates and updates["manager_id"]:
            mgr_user = db.users.find_one({"_id": parse_object_id(updates["manager_id"], "manager_id")})
            if not mgr_user or mgr_user.get("role") != UserRole.PROJECT_MANAGER.value:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Super Admin must assign projects to a Project Manager.",
                )
        if "member_ids" in updates and updates["member_ids"] is not None:
            target_mgr = updates.get("manager_id", project.get("manager_id"))
            existing_set = set(project.get("member_ids", []))
            requested_set = set(updates["member_ids"])
            added = requested_set - existing_set - ({target_mgr} if target_mgr else set())
            if added:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Super Admin cannot assign projects directly to Employees; assign to a Manager.",
                )

    if "status" in updates and updates["status"] is not None:
        updates["status"] = updates["status"].value
    if "milestones" in updates and updates["milestones"] is not None:
        normalized = []
        for m in updates["milestones"]:
            m["id"] = m.get("id") or str(ObjectId())
            normalized.append(m)
        updates["milestones"] = normalized
    updates["updated_at"] = utcnow()

    old_members = set(project.get("member_ids", []))
    old_manager = project.get("manager_id")
    if "manager_id" in updates and updates["manager_id"]:
        m_id = updates["manager_id"]
        current_members = list(updates.get("member_ids", project.get("member_ids", [])))
        if m_id not in current_members:
            current_members.append(m_id)
            updates["member_ids"] = current_members

    db.projects.update_one({"_id": oid}, {"$set": updates})
    updated = db.projects.find_one({"_id": oid})
    log_activity(db, current_user, "project_updated", "project", project_id, f"Updated project '{updated['name']}'.")

    new_members = set(updated.get("member_ids", []))
    added_members = new_members - old_members
    if updated.get("manager_id") and updated.get("manager_id") != old_manager:
        added_members.add(updated["manager_id"])
    for mid in added_members:
        if mid != str(current_user["_id"]):
            create_notification(
                db,
                mid,
                "Project Assigned",
                f"{current_user['full_name']} assigned you to project '{updated['name']}'.",
                category="project",
                entity_type="project",
                entity_id=project_id,
            )

    realtime_manager.emit_sync(
        list(new_members | old_members) + _super_admin_ids(db),
        "project_updated",
        {"project_id": project_id, "name": updated["name"]},
    )

    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    return _enrich_project(updated, user_map, dept_map, db)


@router.delete("/{project_id}", response_model=MessageResponse)
def delete_project(
    project_id: str,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Delete a project and its associated tasks."""
    oid = parse_object_id(project_id, "project_id")
    project = db.projects.find_one({"_id": oid})
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if current_user["role"] != UserRole.SUPER_ADMIN.value and project.get("manager_id") != str(current_user["_id"]):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the project manager or Super Admin can delete this project.")

    affected = list(project.get("member_ids", [])) + _super_admin_ids(db)
    db.tasks.delete_many({"project_id": project_id})
    db.projects.delete_one({"_id": oid})
    log_activity(db, current_user, "project_deleted", "project", project_id, f"Deleted project '{project['name']}'.")
    realtime_manager.emit_sync(affected, "project_deleted", {"project_id": project_id})
    return MessageResponse(message="Project and associated tasks deleted.")
