"""Reports, Analytics, and Role-Aware Dashboard API endpoints."""

import csv
import io
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pymongo.database import Database

from app.core.database import get_db
from app.core.security import UserRole, get_current_user, require_roles
from app.services.backup_service import create_backup, list_backups

router = APIRouter(prefix="/analytics", tags=["Reports & Analytics"])


def _task_is_overdue(t: dict) -> bool:
    if t.get("status") == "done":
        return False
    due = t.get("due_date")
    if not due:
        return False
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    return due < datetime.now(timezone.utc)


def _scoped_projects_and_tasks(user: dict, db: Database):
    role = user["role"]
    uid = str(user["_id"])
    if role == UserRole.SUPER_ADMIN.value:
        projects = list(db.projects.find())
        tasks = list(db.tasks.find())
    else:
        assigned_pids = list({t["project_id"] for t in db.tasks.find({"assignee_id": uid}, {"project_id": 1})})
        or_clauses: List[Dict[str, Any]] = [{"manager_id": uid}, {"member_ids": uid}]
        if assigned_pids:
            from bson import ObjectId
            valid_oids = [ObjectId(pid) for pid in assigned_pids if ObjectId.is_valid(pid)]
            if valid_oids:
                or_clauses.append({"_id": {"$in": valid_oids}})
        projects = list(db.projects.find({"$or": or_clauses}))
        pids = [str(p["_id"]) for p in projects]
        if role == UserRole.EMPLOYEE.value:
            tasks = list(db.tasks.find({"assignee_id": uid}))
        else:
            tasks = list(db.tasks.find({"$or": [{"project_id": {"$in": pids}}, {"assignee_id": uid}]}))
    return projects, tasks


@router.get("/dashboard")
def get_dashboard_metrics(
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Return role-aware KPI metrics and chart datasets for the dashboard."""
    role = current_user["role"]
    projects, tasks = _scoped_projects_and_tasks(current_user, db)

    status_counts = {"todo": 0, "in_progress": 0, "in_review": 0, "done": 0}
    priority_counts = {"low": 0, "medium": 0, "high": 0, "urgent": 0}
    overdue_count = 0

    for t in tasks:
        st = t.get("status", "todo")
        pr = t.get("priority", "medium")
        if st in status_counts:
            status_counts[st] += 1
        if pr in priority_counts:
            priority_counts[pr] += 1
        if _task_is_overdue(t):
            overdue_count += 1

    total_tasks = len(tasks)
    completion_rate = round((status_counts["done"] / total_tasks) * 100, 1) if total_tasks > 0 else 0.0

    # Project progress summary
    project_progress = []
    for p in projects[:8]:
        pid = str(p["_id"])
        ptasks = [t for t in tasks if t.get("project_id") == pid]
        pdone = sum(1 for t in ptasks if t.get("status") == "done")
        pct = round((pdone / len(ptasks)) * 100, 1) if ptasks else 0.0
        project_progress.append(
            {
                "id": pid,
                "name": p["name"],
                "status": p["status"],
                "total_tasks": len(ptasks),
                "completed_tasks": pdone,
                "progress_percent": pct,
            }
        )

    # Super Admin & PM department workload
    dept_workload: List[Dict[str, Any]] = []
    if role in {UserRole.SUPER_ADMIN.value, UserRole.PROJECT_MANAGER.value}:
        depts = list(db.departments.find())
        users_by_dept: Dict[str, List[str]] = {}
        for u in db.users.find({}, {"department_id": 1}):
            did = u.get("department_id")
            if did:
                users_by_dept.setdefault(did, []).append(str(u["_id"]))

        for d in depts:
            did = str(d["_id"])
            member_ids = set(users_by_dept.get(did, []))
            d_tasks = [t for t in tasks if t.get("assignee_id") in member_ids]
            dept_workload.append(
                {
                    "department": d["name"],
                    "members": len(member_ids),
                    "total_tasks": len(d_tasks),
                    "completed_tasks": sum(1 for t in d_tasks if t.get("status") == "done"),
                }
            )

    org_summary = {}
    if role == UserRole.SUPER_ADMIN.value:
        org_summary = {
            "total_users": db.users.count_documents({}),
            "active_users": db.users.count_documents({"status": "active"}),
            "total_departments": db.departments.count_documents({}),
        }

    employee_progress: List[Dict[str, Any]] = []
    if role in {UserRole.SUPER_ADMIN.value, UserRole.PROJECT_MANAGER.value}:
        employees = list(db.users.find({"role": UserRole.EMPLOYEE.value}, {"full_name": 1}))
        for emp in employees:
            eid = str(emp["_id"])
            etasks = [t for t in tasks if t.get("assignee_id") == eid]
            if role == UserRole.PROJECT_MANAGER.value and not etasks:
                continue
            edone = sum(1 for t in etasks if t.get("status") == "done")
            eprog = sum(1 for t in etasks if t.get("status") in {"in_progress", "in_review"})
            epct = round((edone / len(etasks)) * 100, 1) if etasks else 0.0
            employee_progress.append(
                {
                    "id": eid,
                    "full_name": emp["full_name"],
                    "total_tasks": len(etasks),
                    "completed_tasks": edone,
                    "in_progress_tasks": eprog,
                    "completion_percent": epct,
                }
            )

    return {
        "role": role,
        "kpis": {
            "total_projects": len(projects),
            "assigned_projects": sum(1 for p in projects if p.get("manager_id")),
            "active_projects": sum(1 for p in projects if p.get("status") == "active"),
            "completed_projects": sum(1 for p in projects if p.get("status") == "completed"),
            "total_tasks": total_tasks,
            "completed_tasks": status_counts["done"],
            "overdue_tasks": overdue_count,
            "completion_rate": completion_rate,
        },
        "org_summary": org_summary,
        "employee_progress": employee_progress,
        "charts": {
            "task_status": status_counts,
            "task_priority": priority_counts,
            "project_progress": project_progress,
            "department_workload": dept_workload,
        },
    }


@router.get("/super-admin")
def get_super_admin_dashboard_metrics(
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Strictly Super Admin-only organization-wide metrics."""
    return get_dashboard_metrics(current_user=current_user, db=db)


@router.get("/manager")
def get_manager_dashboard_metrics(
    current_user: dict = Depends(require_roles(UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Strictly Project Manager-only metrics for managed projects & team tasks."""
    return get_dashboard_metrics(current_user=current_user, db=db)


@router.get("/employee")
def get_employee_dashboard_metrics(
    current_user: dict = Depends(require_roles(UserRole.EMPLOYEE)),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Strictly Employee-only personal tasks & assigned projects metrics."""
    return get_dashboard_metrics(current_user=current_user, db=db)


@router.get("/activity-history")
def get_role_scoped_activity_history(
    category: str = "all",
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Return complete, role-scoped project, task, and activity history from the database."""
    role = current_user["role"]
    uid = str(current_user["_id"])
    projects, tasks = _scoped_projects_and_tasks(current_user, db)
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}

    project_ids = {str(p["_id"]) for p in projects}
    task_ids = {str(t["_id"]) for t in tasks}

    project_summary = []
    for p in projects:
        pid = str(p["_id"])
        ptasks = [t for t in tasks if t.get("project_id") == pid]
        done_cnt = sum(1 for t in ptasks if t.get("status") == "done")
        pending_cnt = len(ptasks) - done_cnt
        pct = round((done_cnt / len(ptasks)) * 100, 1) if ptasks else 0.0
        project_summary.append(
            {
                "id": pid,
                "name": p["name"],
                "status": p.get("status", "planning"),
                "created_at": p["created_at"].isoformat() if p.get("created_at") else None,
                "manager_name": user_map.get(p.get("manager_id"), "Unassigned"),
                "completed_tasks": done_cnt,
                "pending_tasks": pending_cnt,
                "total_tasks": len(ptasks),
                "progress_percent": pct,
            }
        )

    log_query: Dict[str, Any] = {}
    if category != "all":
        log_query["entity_type"] = category

    all_logs = list(db.activity_logs.find(log_query).sort("created_at", -1).limit(200))
    filtered_logs = []
    for log in all_logs:
        etype = log.get("entity_type", "")
        eid = log.get("entity_id", "")
        actor = log.get("actor_id", "")
        if role == UserRole.SUPER_ADMIN.value:
            include = True
        elif etype == "project":
            include = eid in project_ids
        elif etype == "task":
            include = eid in task_ids or actor == uid
        else:
            include = actor == uid

        if include:
            filtered_logs.append(
                {
                    "id": str(log["_id"]),
                    "actor_name": log.get("actor_name", "System"),
                    "action": log.get("action", ""),
                    "entity_type": etype,
                    "entity_id": eid,
                    "details": log.get("details", ""),
                    "created_at": log["created_at"].isoformat() if log.get("created_at") else None,
                }
            )
        if len(filtered_logs) >= 60:
            break

    return {
        "role": role,
        "projects": project_summary,
        "activities": filtered_logs,
    }


@router.get("/history")
def get_complete_project_and_task_history(
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Super Admin: Complete historical record of all projects, assignments, tasks, and audit logs."""
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    projects = list(db.projects.find().sort("created_at", -1))
    all_tasks = list(db.tasks.find())

    project_history = []
    for p in projects:
        pid = str(p["_id"])
        ptasks = [t for t in all_tasks if t.get("project_id") == pid]
        completed = [t for t in ptasks if t.get("status") == "done"]
        in_progress = [t for t in ptasks if t.get("status") in {"in_progress", "in_review"}]
        worker_ids = {t.get("assignee_id") for t in ptasks if t.get("assignee_id")} | set(p.get("member_ids", []))
        workers = [user_map[w] for w in worker_ids if w in user_map and w != p.get("manager_id")]
        pct = round((len(completed) / len(ptasks)) * 100, 1) if ptasks else 0.0

        project_history.append(
            {
                "id": pid,
                "name": p["name"],
                "status": p.get("status", "planning"),
                "created_at": p["created_at"].isoformat() if p.get("created_at") else None,
                "end_date": p["end_date"].isoformat() if p.get("end_date") else None,
                "manager_name": user_map.get(p.get("manager_id"), "Unassigned"),
                "employees": workers,
                "total_tasks": len(ptasks),
                "completed_tasks": len(completed),
                "in_progress_tasks": len(in_progress),
                "progress_percent": pct,
            }
        )

    audit_logs = []
    for log in db.activity_logs.find().sort("created_at", -1).limit(50):
        audit_logs.append(
            {
                "actor_name": log.get("actor_name", "System"),
                "action": log.get("action", ""),
                "entity_type": log.get("entity_type", ""),
                "details": log.get("details", ""),
                "created_at": log["created_at"].isoformat() if log.get("created_at") else None,
            }
        )

    return {
        "total_projects_created": len(projects),
        "completed_projects": sum(1 for p in projects if p.get("status") == "completed"),
        "project_history": project_history,
        "audit_logs": audit_logs,
    }


@router.post("/backup")
def trigger_database_backup(
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
) -> Dict[str, Any]:
    """Super Admin: Create an on-demand JSON backup of all database collections."""
    return create_backup(db, label="admin")


@router.get("/backups")
def get_database_backups(
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
) -> List[Dict[str, Any]]:
    """Super Admin: List available database backups."""
    return list_backups()


@router.get("/export/tasks.csv")
def export_tasks_csv(
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Export accessible tasks as a downloadable CSV report."""
    _, tasks = _scoped_projects_and_tasks(current_user, db)
    project_map = {str(p["_id"]): p["name"] for p in db.projects.find({}, {"name": 1})}
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Task ID", "Title", "Project", "Assignee", "Status", "Priority", "Due Date", "Overdue"])
    for t in tasks:
        due = t.get("due_date")
        writer.writerow(
            [
                str(t["_id"]),
                t.get("title", ""),
                project_map.get(t.get("project_id"), ""),
                user_map.get(t.get("assignee_id"), "Unassigned"),
                t.get("status", ""),
                t.get("priority", ""),
                due.isoformat() if due else "",
                "Yes" if _task_is_overdue(t) else "No",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=taskflow_tasks_report.csv"},
    )
