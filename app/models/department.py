"""Department Pydantic models."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: Optional[str] = Field(default="", max_length=500)
    head_id: Optional[str] = None


class DepartmentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    head_id: Optional[str] = None


class DepartmentOut(BaseModel):
    id: str
    name: str
    description: str = ""
    head_id: Optional[str] = None
    head_name: Optional[str] = None
    member_count: int = 0
    created_at: datetime
    updated_at: datetime
