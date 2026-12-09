"""Pydantic models for TaskFlow Intelligence AI module."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class TaskGenerateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    project_id: Optional[str] = None
    context: str = Field(default="", max_length=1500)


class TaskGenerateResponse(BaseModel):
    title: str
    description: str
    suggested_subtasks: List[str]
    suggested_priority: str
    suggested_deadline_days: int
    rationale: str
    requires_confirmation: bool = True
    provider_used: str


class ProjectPlanRequest(BaseModel):
    project_name: str = Field(min_length=3, max_length=120)
    goal: str = Field(min_length=5, max_length=2000)
    duration_weeks: int = Field(default=6, ge=1, le=52)


class PlannedTaskItem(BaseModel):
    title: str
    description: str
    priority: str
    estimated_days: int
    milestone_title: str


class PlannedMilestoneItem(BaseModel):
    title: str
    description: str
    target_week: int


class ProjectPlanResponse(BaseModel):
    project_name: str
    summary: str
    milestones: List[PlannedMilestoneItem]
    task_structures: List[PlannedTaskItem]
    requires_confirmation: bool = True
    provider_used: str


class ProjectInsightsRequest(BaseModel):
    project_id: str


class ProjectInsightsResponse(BaseModel):
    project_id: str
    project_name: str
    progress_summary: str
    overdue_tasks: List[Dict[str, Any]]
    risks: List[str]
    recommendations: List[str]
    provider_used: str


class AIAssistantRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1500)
    project_id: Optional[str] = None


class AIAssistantResponse(BaseModel):
    answer: str
    referenced_entities: List[Dict[str, str]] = Field(default_factory=list)
    scope_note: str
    provider_used: str


class AIStatusResponse(BaseModel):
    enabled: bool
    provider: str
    model: str
    hourly_limit: int
    used_this_hour: int
    remaining_this_hour: int
