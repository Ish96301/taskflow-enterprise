"""User and Employee Management API endpoints."""

import secrets
import string
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pymongo.database import Database

from app.core.database import get_db
from app.core.security import UserRole, get_current_user, hash_password, require_roles
from app.models.common import MessageResponse, parse_object_id, serialize_doc, utcnow
from app.models.user import UserCreate, UserCreatedResponse, UserOut, UserUpdate
from app.services.activity_service import log_activity

router = APIRouter(prefix="/users", tags=["Users & Employees"])


def _generate_temp_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _generate_unique_username(db: Database, email: str, requested: Optional[str]) -> str:
    base = (requested or email.split("@")[0]).lower().strip()
    base = "".join(ch for ch in base if ch.isalnum() or ch in "._-") or "user"
    candidate = base
    suffix = 1
    while db.users.find_one({"username": candidate}):
        candidate = f"{base}{suffix}"
        suffix += 1
    return candidate


def _enrich_user(doc: dict, dept_map: dict) -> UserOut:
    data = serialize_doc(doc)
    data.pop("password_hash", None)
    data["department_name"] = dept_map.get(data.get("department_id"))
    return UserOut(**data)


@router.get("", response_model=List[UserOut])
def list_users(
    role: Optional[UserRole] = Query(default=None),
    department_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """List users/employees. All authenticated users can view team directory; sensitive fields are omitted."""
    query: dict = {}
    if role:
        query["role"] = role.value
    if department_id:
        query["department_id"] = department_id
    if search:
        query["$or"] = [
            {"full_name": {"$regex": search, "$options": "i"}},
            {"email": {"$regex": search, "$options": "i"}},
            {"job_title": {"$regex": search, "$options": "i"}},
        ]

    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    users = list(db.users.find(query).sort("full_name", 1))
    return [_enrich_user(u, dept_map) for u in users]


@router.post("", response_model=UserCreatedResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Create a new user/employee with automatic username & password setup if omitted."""
    if current_user["role"] != UserRole.SUPER_ADMIN.value and payload.role != UserRole.EMPLOYEE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admins can assign Super Admin or Project Manager roles.",
        )

    email = payload.email.lower().strip()
    if db.users.find_one({"email": email}):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already exists.")

    if payload.department_id:
        dept_oid = parse_object_id(payload.department_id, "department_id")
        if not db.departments.find_one({"_id": dept_oid}):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    username = _generate_unique_username(db, email, payload.username)
    raw_password = payload.password if payload.password else _generate_temp_password()
    was_auto_generated = payload.password is None

    now = utcnow()
    doc = {
        "full_name": payload.full_name.strip(),
        "email": email,
        "username": username,
        "password_hash": hash_password(raw_password),
        "role": payload.role.value,
        "status": "active",
        "department_id": payload.department_id,
        "job_title": payload.job_title or "Team Member",
        "phone": payload.phone,
        "avatar_color": "#4f46e5",
        "must_change_password": was_auto_generated,
        "created_at": now,
        "updated_at": now,
    }
    res = db.users.insert_one(doc)
    doc["_id"] = res.inserted_id
    log_activity(db, current_user, "user_created", "user", str(res.inserted_id), f"Created user {email} ({payload.role.value}).")

    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    enriched = _enrich_user(doc, dept_map)
    return UserCreatedResponse(**enriched.model_dump(), generated_password=raw_password)


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: str,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Retrieve a single user by ID."""
    oid = parse_object_id(user_id, "user_id")
    user = db.users.find_one({"_id": oid})
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    return _enrich_user(user, dept_map)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: str,
    payload: UserUpdate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER)),
    db: Database = Depends(get_db),
):
    """Update employee details, role, or status."""
    oid = parse_object_id(user_id, "user_id")
    target = db.users.find_one({"_id": oid})
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    if current_user["role"] != UserRole.SUPER_ADMIN.value:
        if payload.role is not None or payload.status is not None or target.get("role") != UserRole.EMPLOYEE.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only Super Admins can modify roles, account status, or non-employee accounts.",
            )

    updates = payload.model_dump(exclude_unset=True)
    if "role" in updates and updates["role"] is not None:
        updates["role"] = updates["role"].value
    if "status" in updates and updates["status"] is not None:
        updates["status"] = updates["status"].value
    if updates.get("department_id"):
        dept_oid = parse_object_id(updates["department_id"], "department_id")
        if not db.departments.find_one({"_id": dept_oid}):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    updates["updated_at"] = utcnow()
    db.users.update_one({"_id": oid}, {"$set": updates})
    updated = db.users.find_one({"_id": oid})
    log_activity(db, current_user, "user_updated", "user", user_id, f"Updated user {updated['email']}.")

    dept_map = {str(d["_id"]): d["name"] for d in db.departments.find({}, {"name": 1})}
    return _enrich_user(updated, dept_map)


@router.delete("/{user_id}", response_model=MessageResponse)
def delete_user(
    user_id: str,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
):
    """Deactivate or delete a user (Super Admin only; prevents self-deletion)."""
    if str(current_user["_id"]) == user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot delete your own account.")
    oid = parse_object_id(user_id, "user_id")
    res = db.users.delete_one({"_id": oid})
    if res.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    log_activity(db, current_user, "user_deleted", "user", user_id, "Deleted user account.")
    return MessageResponse(message="User deleted successfully.")
