"""Project and Milestone Pydantic models."""

from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field


class ProjectStatus(str, Enum):
    PLANNING = "planning"
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class MilestoneSchema(BaseModel):
    id: Optional[str] = None
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    due_date: Optional[datetime] = None
    completed: bool = False


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)
    status: ProjectStatus = ProjectStatus.PLANNING
    department_id: Optional[str] = None
    manager_id: Optional[str] = None
    member_ids: List[str] = Field(default_factory=list)
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    milestones: List[MilestoneSchema] = Field(default_factory=list)


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[ProjectStatus] = None
    department_id: Optional[str] = None
    manager_id: Optional[str] = None
    member_ids: Optional[List[str]] = None
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    milestones: Optional[List[MilestoneSchema]] = None


class ProjectOut(BaseModel):
    id: str
    name: str
    description: str = ""
    status: ProjectStatus
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    manager_id: Optional[str] = None
    manager_name: Optional[str] = None
    member_ids: List[str] = Field(default_factory=list)
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    milestones: List[MilestoneSchema] = Field(default_factory=list)
    task_count: int = 0
    completed_task_count: int = 0
    progress_percent: float = 0.0
    created_at: datetime
    updated_at: datetime
