"""User and Employee Pydantic models."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from app.core.security import UserRole


class UserStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    username: Optional[str] = Field(default=None, min_length=3, max_length=40)
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    auto_generate_password: bool = True
    role: UserRole = UserRole.EMPLOYEE
    department_id: Optional[str] = None
    job_title: Optional[str] = Field(default="Software Engineer", max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)


class UserUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    role: Optional[UserRole] = None
    status: Optional[UserStatus] = None
    department_id: Optional[str] = None
    job_title: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)


class UserOut(BaseModel):
    id: str
    full_name: str
    email: EmailStr
    username: Optional[str] = None
    role: UserRole
    status: UserStatus
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    job_title: Optional[str] = None
    phone: Optional[str] = None
    avatar_color: Optional[str] = "#4f46e5"
    must_change_password: bool = False
    created_at: datetime
    updated_at: datetime


class UserCreatedResponse(UserOut):
    generated_password: Optional[str] = None
