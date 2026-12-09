"""Department Management API endpoints."""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.database import Database

from app.core.database import get_db
from app.core.security import UserRole, get_current_user, require_roles
from app.models.common import MessageResponse, parse_object_id, serialize_doc, utcnow
from app.models.department import DepartmentCreate, DepartmentOut, DepartmentUpdate
from app.services.activity_service import log_activity

router = APIRouter(prefix="/departments", tags=["Departments"])


def _enrich_department(doc: dict, user_map: dict, db: Database) -> DepartmentOut:
    data = serialize_doc(doc)
    data["head_name"] = user_map.get(data.get("head_id"))
    data["member_count"] = db.users.count_documents({"department_id": data["id"]})
    return DepartmentOut(**data)


@router.get("", response_model=List[DepartmentOut])
def list_departments(
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """List all departments with head name and member count."""
    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    depts = list(db.departments.find().sort("name", 1))
    return [_enrich_department(d, user_map, db) for d in depts]


@router.post("", response_model=DepartmentOut, status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
):
    """Create a new department (Super Admin only)."""
    name = payload.name.strip()
    if db.departments.find_one({"name": {"$regex": f"^{name}$", "$options": "i"}}):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Department already exists.")

    if payload.head_id:
        head_oid = parse_object_id(payload.head_id, "head_id")
        if not db.users.find_one({"_id": head_oid}):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department head user not found.")

    now = utcnow()
    doc = {
        "name": name,
        "description": payload.description or "",
        "head_id": payload.head_id,
        "created_at": now,
        "updated_at": now,
    }
    res = db.departments.insert_one(doc)
    doc["_id"] = res.inserted_id
    log_activity(db, current_user, "department_created", "department", str(res.inserted_id), f"Created department '{name}'.")

    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    return _enrich_department(doc, user_map, db)


@router.patch("/{department_id}", response_model=DepartmentOut)
def update_department(
    department_id: str,
    payload: DepartmentUpdate,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
):
    """Update department details (Super Admin only)."""
    oid = parse_object_id(department_id, "department_id")
    if not db.departments.find_one({"_id": oid}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")

    updates = payload.model_dump(exclude_unset=True)
    if updates.get("head_id"):
        head_oid = parse_object_id(updates["head_id"], "head_id")
        if not db.users.find_one({"_id": head_oid}):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department head user not found.")

    updates["updated_at"] = utcnow()
    db.departments.update_one({"_id": oid}, {"$set": updates})
    updated = db.departments.find_one({"_id": oid})
    log_activity(db, current_user, "department_updated", "department", department_id, f"Updated department '{updated['name']}'.")

    user_map = {str(u["_id"]): u["full_name"] for u in db.users.find({}, {"full_name": 1})}
    return _enrich_department(updated, user_map, db)


@router.delete("/{department_id}", response_model=MessageResponse)
def delete_department(
    department_id: str,
    current_user: dict = Depends(require_roles(UserRole.SUPER_ADMIN)),
    db: Database = Depends(get_db),
):
    """Delete a department and clear department_id from its members."""
    oid = parse_object_id(department_id, "department_id")
    res = db.departments.delete_one({"_id": oid})
    if res.deleted_count == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found.")
    db.users.update_many({"department_id": department_id}, {"$set": {"department_id": None}})
    log_activity(db, current_user, "department_deleted", "department", department_id, "Deleted department.")
    return MessageResponse(message="Department deleted successfully.")
