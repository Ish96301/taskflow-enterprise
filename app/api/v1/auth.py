"""Authentication, token refresh, profile, and password endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pymongo.database import Database

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    UserRole,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    hash_password,
    role_dashboard_url,
    verify_password,
)
from app.models.auth import (
    LoginRequest,
    PasswordChangeRequest,
    ProfileUpdateRequest,
    RefreshTokenRequest,
    RegisterRequest,
    TokenResponse,
)
from app.models.common import MessageResponse, parse_object_id, serialize_doc, utcnow
from app.services.activity_service import log_activity

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _safe_user(user: dict, db: Database) -> dict:
    data = serialize_doc(user)
    data.pop("password_hash", None)
    dept_id = data.get("department_id")
    if dept_id:
        try:
            dept = db.departments.find_one({"_id": parse_object_id(dept_id, "department_id")})
            data["department_name"] = dept["name"] if dept else None
        except HTTPException:
            data["department_name"] = None
    return data


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, response: Response, db: Database = Depends(get_db)):
    """Authenticate user with email or username and issue role-scoped JWT tokens."""
    ident = (payload.identifier or payload.email or "").lower().strip()
    if not ident:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Email or username is required.")

    user = db.users.find_one({"$or": [{"email": ident}, {"username": ident}]})
    if not user or not verify_password(payload.password, user.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/username or password.",
        )
    if user.get("status") != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive. Please contact your Super Admin.",
        )

    settings = get_settings()
    user_id = str(user["_id"])
    role = user["role"]
    access_token = create_access_token(subject=user_id, role=role)
    refresh_token = create_refresh_token(subject=user_id, role=role)

    response.set_cookie(
        key="taskflow_access_token",
        value=access_token,
        httponly=True,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

    log_activity(db, user, "user_login", "user", user_id, "User signed in.")
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        redirect_url=role_dashboard_url(role),
        user=_safe_user(user, db),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, response: Response, db: Database = Depends(get_db)):
    """Self-register a new Employee account (always assigned lowest-privilege Employee role)."""
    email = payload.email.lower().strip()
    if db.users.find_one({"email": email}):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered.")

    dept_id = None
    if payload.department_id:
        parse_object_id(payload.department_id, "department_id")
        dept_id = payload.department_id

    username = (payload.username or email.split("@")[0]).lower().strip()
    if db.users.find_one({"username": username}):
        username = f"{username}.{str(utcnow().timestamp()).replace('.', '')[-4:]}"

    now = utcnow()
    user_doc = {
        "full_name": payload.full_name.strip(),
        "email": email,
        "username": username,
        "password_hash": hash_password(payload.password),
        "role": UserRole.EMPLOYEE.value,
        "status": "active",
        "department_id": dept_id,
        "job_title": payload.job_title or "Team Member",
        "phone": None,
        "avatar_color": "#4f46e5",
        "must_change_password": False,
        "created_at": now,
        "updated_at": now,
    }
    res = db.users.insert_one(user_doc)
    user_doc["_id"] = res.inserted_id

    settings = get_settings()
    user_id = str(res.inserted_id)
    access_token = create_access_token(subject=user_id, role=UserRole.EMPLOYEE.value)
    refresh_token = create_refresh_token(subject=user_id, role=UserRole.EMPLOYEE.value)

    response.set_cookie(
        key="taskflow_access_token",
        value=access_token,
        httponly=True,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    log_activity(db, user_doc, "user_registered", "user", user_id, "Self-registered employee account.")
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        redirect_url=role_dashboard_url(UserRole.EMPLOYEE.value),
        user=_safe_user(user_doc, db),
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(payload: RefreshTokenRequest, response: Response, db: Database = Depends(get_db)):
    """Exchange a valid refresh token for a new access & refresh token pair."""
    decoded = decode_token(payload.refresh_token, expected_type="refresh")
    user_oid = parse_object_id(decoded["sub"], "user_id")
    user = db.users.find_one({"_id": user_oid})
    if not user or user.get("status") != "active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable.")

    settings = get_settings()
    user_id = str(user["_id"])
    access_token = create_access_token(subject=user_id, role=user["role"])
    new_refresh = create_refresh_token(subject=user_id, role=user["role"])
    response.set_cookie(
        key="taskflow_access_token",
        value=access_token,
        httponly=True,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        redirect_url=role_dashboard_url(user["role"]),
        user=_safe_user(user, db),
    )


@router.post("/logout", response_model=MessageResponse)
def logout(response: Response):
    """Clear authentication cookie."""
    response.delete_cookie("taskflow_access_token")
    return MessageResponse(message="Logged out successfully.")


@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user), db: Database = Depends(get_db)):
    """Return current authenticated user profile."""
    return _safe_user(current_user, db)


@router.patch("/me")
def update_me(
    payload: ProfileUpdateRequest,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Update current user's own profile fields."""
    updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not updates:
        return _safe_user(current_user, db)
    updates["updated_at"] = utcnow()
    db.users.update_one({"_id": current_user["_id"]}, {"$set": updates})
    updated = db.users.find_one({"_id": current_user["_id"]})
    log_activity(db, updated, "profile_updated", "user", str(updated["_id"]), "Updated own profile.")
    return _safe_user(updated, db)


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    payload: PasswordChangeRequest,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Change current user's password after verifying current password."""
    if not verify_password(payload.current_password, current_user.get("password_hash", "")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    db.users.update_one(
        {"_id": current_user["_id"]},
        {"$set": {"password_hash": hash_password(payload.new_password), "updated_at": utcnow()}},
    )
    log_activity(db, current_user, "password_changed", "user", str(current_user["_id"]), "Password changed.")
    return MessageResponse(message="Password updated successfully.")
