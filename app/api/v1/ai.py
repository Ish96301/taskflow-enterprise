"""TaskFlow Intelligence AI API endpoints."""

from fastapi import APIRouter, Depends
from pymongo.database import Database

from app.ai.intelligence_service import (
    analyze_project_insights,
    answer_assistant_query,
    generate_project_plan,
    generate_task_suggestions,
)
from app.ai.rate_limiter import get_usage_stats
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.ai import (
    AIAssistantRequest,
    AIAssistantResponse,
    AIStatusResponse,
    ProjectInsightsRequest,
    ProjectInsightsResponse,
    ProjectPlanRequest,
    ProjectPlanResponse,
    TaskGenerateRequest,
    TaskGenerateResponse,
)

router = APIRouter(prefix="/ai", tags=["TaskFlow Intelligence (AI)"])


@router.get("/status", response_model=AIStatusResponse)
def get_ai_status(
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """Return AI feature availability and current user's hourly quota (never exposes API keys)."""
    settings = get_settings()
    stats = get_usage_stats(db, str(current_user["_id"]))
    return AIStatusResponse(
        enabled=settings.AI_ENABLED,
        provider=settings.AI_PROVIDER if settings.AI_ENABLED else "disabled",
        model=settings.AI_MODEL if settings.AI_ENABLED else "none",
        hourly_limit=stats["limit"],
        used_this_hour=stats["used"],
        remaining_this_hour=stats["remaining"],
    )


@router.post("/task-generator", response_model=TaskGenerateResponse)
def ai_task_generator(
    payload: TaskGenerateRequest,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """AI Feature 01: Generate task description, subtasks, priority, and deadline for user review."""
    return generate_task_suggestions(payload, current_user, db)


@router.post("/project-planner", response_model=ProjectPlanResponse)
def ai_project_planner(
    payload: ProjectPlanRequest,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """AI Feature 02: Generate project milestones and task structures for user review."""
    return generate_project_plan(payload, current_user, db)


@router.post("/project-insights", response_model=ProjectInsightsResponse)
def ai_project_insights(
    payload: ProjectInsightsRequest,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """AI Feature 03: Summarize project progress, overdue tasks, risks, and recommendations."""
    return analyze_project_insights(payload, current_user, db)


@router.post("/assistant", response_model=AIAssistantResponse)
def ai_assistant(
    payload: AIAssistantRequest,
    current_user: dict = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    """AI Feature 04: Natural language queries over projects and tasks within user's RBAC scope."""
    return answer_assistant_query(payload, current_user, db)
