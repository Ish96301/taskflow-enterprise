"""Authentication and profile Pydantic models."""

from typing import Optional
from pydantic import BaseModel, EmailStr, Field

from app.core.security import UserRole


class LoginRequest(BaseModel):
    identifier: Optional[str] = Field(default=None, min_length=2, max_length=120)
    email: Optional[EmailStr] = None
    password: str = Field(min_length=6, max_length=128)


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    username: Optional[str] = Field(default=None, min_length=3, max_length=40)
    password: str = Field(min_length=8, max_length=128)
    job_title: Optional[str] = Field(default="Team Member", max_length=100)
    department_id: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    redirect_url: str
    user: dict


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=6, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    job_title: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)
    avatar_color: Optional[str] = Field(default=None, max_length=20)
