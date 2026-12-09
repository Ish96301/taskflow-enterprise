"""Comments, Notifications, and Activity Log Pydantic models."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field


class CommentCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)


class CommentOut(BaseModel):
    id: str
    task_id: str
    author_id: str
    author_name: str
    author_role: str
    content: str
    created_at: datetime


class NotificationOut(BaseModel):
    id: str
    user_id: str
    title: str
    message: str
    category: str = "system"
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    is_read: bool = False
    created_at: datetime


class ActivityLogOut(BaseModel):
    id: str
    actor_id: str
    actor_name: str
    action: str
    entity_type: str
    entity_id: str
    details: str = ""
    created_at: datetime
