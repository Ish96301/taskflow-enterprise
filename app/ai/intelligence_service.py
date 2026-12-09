"""TaskFlow Intelligence service layer implementing the 4 AI features."""

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import HTTPException, status
from pymongo.database import Database

from app.ai.provider import MockRuleBasedProvider, get_ai_provider
from app.ai.rate_limiter import check_and_record_ai_usage
from app.ai.sanitizer import sanitize_project_context, sanitize_text
from app.core.config import get_settings
from app.core.security import UserRole
from app.models.ai import (
    AIAssistantRequest,
    AIAssistantResponse,
    PlannedMilestoneItem,
    PlannedTaskItem,
    ProjectInsightsRequest,
    ProjectInsightsResponse,
    ProjectPlanRequest,
    ProjectPlanResponse,
    TaskGenerateRequest,
    TaskGenerateResponse,
)
from app.models.common import parse_object_id


def _accessible_projects(user: dict, db: Database) -> List[dict]:
    if user["role"] == UserRole.SUPER_ADMIN.value:
        return list(db.projects.find())
    uid = str(user["_id"])
    return list(db.projects.find({"$or": [{"manager_id": uid}, {"member_ids": uid}]}))


def _verify_project_access(project_id: str, user: dict, db: Database) -> dict:
    oid = parse_object_id(project_id, "project_id")
    project = db.projects.find_one({"_id": oid})
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    if user["role"] != UserRole.SUPER_ADMIN.value:
        uid = str(user["_id"])
        if project.get("manager_id") != uid and uid not in project.get("member_ids", []):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this project.")
    return project


def generate_task_suggestions(
    payload: TaskGenerateRequest,
    user: dict,
    db: Database,
) -> TaskGenerateResponse:
    """AI Feature 01: Generate task description, subtasks, priority, and deadline suggestion."""
    settings = get_settings()
    provider = get_ai_provider(settings)
    check_and_record_ai_usage(db, str(user["_id"]), "task_generator")

    project_ctx = ""
    if payload.project_id:
        proj = _verify_project_access(payload.project_id, user, db)
        project_ctx = f"Project: {sanitize_text(proj['name'])} - {sanitize_text(proj.get('description', ''))[:250]}"

    if isinstance(provider, MockRuleBasedProvider):
        title_lower = payload.title.lower()
        priority = "high" if any(k in title_lower for k in ("security", "auth", "urgent", "prod", "bug")) else "medium"
        deadline_days = 3 if priority == "high" else 7
        return TaskGenerateResponse(
            title=payload.title,
            description=(
                f"Implement and validate '{payload.title}'. "
                f"{('Context: ' + sanitize_text(payload.context)) if payload.context else ''} "
                "Ensure peer review, unit tests, and documentation are completed before marking Done."
            ).strip(),
            suggested_subtasks=[
                f"Define technical requirements for {payload.title}",
                "Implement core logic and error handling",
                "Write automated tests and verify edge cases",
                "Complete code review and update documentation",
            ],
            suggested_priority=priority,
            suggested_deadline_days=deadline_days,
            rationale="Generated using TaskFlow structured engineering heuristics. Please review and edit before saving.",
            requires_confirmation=True,
            provider_used=provider.name,
        )

    system_prompt = (
        "You are TaskFlow Intelligence, an enterprise project management assistant. "
        "Return JSON with keys: description (string), suggested_subtasks (array of 3-5 short strings), "
        "suggested_priority (one of: low, medium, high, urgent), suggested_deadline_days (integer 1-30), rationale (string)."
    )
    user_prompt = f"Task Title: {sanitize_text(payload.title)}\n{project_ctx}\nAdditional Context: {sanitize_text(payload.context)}"
    data = provider.generate_json(system_prompt, user_prompt)

    priority = str(data.get("suggested_priority", "medium")).lower()
    if priority not in {"low", "medium", "high", "urgent"}:
        priority = "medium"

    return TaskGenerateResponse(
        title=payload.title,
        description=str(data.get("description", "")),
        suggested_subtasks=[str(s) for s in data.get("suggested_subtasks", [])[:6]],
        suggested_priority=priority,
        suggested_deadline_days=max(1, min(60, int(data.get("suggested_deadline_days", 5)))),
        rationale=str(data.get("rationale", "AI-generated suggestion.")),
        requires_confirmation=True,
        provider_used=provider.name,
    )


def generate_project_plan(
    payload: ProjectPlanRequest,
    user: dict,
    db: Database,
) -> ProjectPlanResponse:
    """AI Feature 02: Generate project breakdown, milestones, and task structures."""
    if user["role"] not in {UserRole.SUPER_ADMIN.value, UserRole.PROJECT_MANAGER.value}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Super Admins and Project Managers can generate project plans.",
        )

    settings = get_settings()
    provider = get_ai_provider(settings)
    check_and_record_ai_usage(db, str(user["_id"]), "project_planner")

    if isinstance(provider, MockRuleBasedProvider):
        w = payload.duration_weeks
        m1_w = max(1, w // 3)
        m2_w = max(2, (2 * w) // 3)
        milestones = [
            PlannedMilestoneItem(title="Discovery & Architecture", description="Finalize requirements, schema, and technical design.", target_week=m1_w),
            PlannedMilestoneItem(title="Core Implementation", description="Build primary features, APIs, and integrations.", target_week=m2_w),
            PlannedMilestoneItem(title="QA, Security & Launch", description="Complete testing, hardening, and production rollout.", target_week=w),
        ]
        tasks = [
            PlannedTaskItem(title=f"Define architecture for {payload.project_name}", description="Document system components and data flows.", priority="high", estimated_days=4, milestone_title="Discovery & Architecture"),
            PlannedTaskItem(title="Set up core backend services & database", description="Implement API endpoints and data validation.", priority="high", estimated_days=6, milestone_title="Core Implementation"),
            PlannedTaskItem(title="Build frontend UI & user workflows", description="Create responsive views and connect APIs.", priority="medium", estimated_days=6, milestone_title="Core Implementation"),
            PlannedTaskItem(title="Execute security & regression testing", description="Verify RBAC, edge cases, and deployment readiness.", priority="urgent", estimated_days=4, milestone_title="QA, Security & Launch"),
        ]
        return ProjectPlanResponse(
            project_name=payload.project_name,
            summary=f"Structured {w}-week delivery plan for '{payload.project_name}' focused on: {sanitize_text(payload.goal)[:200]}",
            milestones=milestones,
            task_structures=tasks,
            requires_confirmation=True,
            provider_used=provider.name,
        )

    system_prompt = (
        "You are TaskFlow Intelligence, an enterprise project planner. "
        "Return JSON with keys: summary (string), milestones (array of {title, description, target_week}), "
        "task_structures (array of {title, description, priority, estimated_days, milestone_title}). "
        "Priority must be one of low, medium, high, urgent."
    )
    user_prompt = (
        f"Project Name: {sanitize_text(payload.project_name)}\n"
        f"Duration Weeks: {payload.duration_weeks}\n"
        f"Goal: {sanitize_text(payload.goal)}"
    )
    data = provider.generate_json(system_prompt, user_prompt)
    milestones = [PlannedMilestoneItem(**m) for m in data.get("milestones", [])[:6]]
    tasks = [PlannedTaskItem(**t) for t in data.get("task_structures", [])[:12]]

    return ProjectPlanResponse(
        project_name=payload.project_name,
        summary=str(data.get("summary", "")),
        milestones=milestones,
        task_structures=tasks,
        requires_confirmation=True,
        provider_used=provider.name,
    )


def analyze_project_insights(
    payload: ProjectInsightsRequest,
    user: dict,
    db: Database,
) -> ProjectInsightsResponse:
    """AI Feature 03: Summarize project progress, overdue tasks, risks, and recommendations."""
    project = _verify_project_access(payload.project_id, user, db)
    settings = get_settings()
    provider = get_ai_provider(settings)
    check_and_record_ai_usage(db, str(user["_id"]), "project_insights")

    tasks = list(db.tasks.find({"project_id": payload.project_id}))
    now = datetime.now(timezone.utc)
    overdue_tasks = []
    done_count = 0
    urgent_open = 0

    for t in tasks:
        if t.get("status") == "done":
            done_count += 1
            continue
        if t.get("priority") in {"high", "urgent"}:
            urgent_open += 1
        due = t.get("due_date")
        if due:
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            if due < now:
                overdue_tasks.append(
                    {
                        "id": str(t["_id"]),
                        "title": t.get("title", ""),
                        "priority": t.get("priority", "medium"),
                        "due_date": due.isoformat(),
                    }
                )

    total = len(tasks)
    pct = round((done_count / total) * 100, 1) if total > 0 else 0.0

    if isinstance(provider, MockRuleBasedProvider):
        risks = []
        if overdue_tasks:
            risks.append(f"{len(overdue_tasks)} task(s) are currently overdue and may delay upcoming milestones.")
        if urgent_open > 0:
            risks.append(f"{urgent_open} high/urgent priority task(s) remain open.")
        if not risks:
            risks.append("No immediate schedule risks detected based on current task due dates.")

        recs = [
            "Review overdue items in the next standup and reassign or adjust deadlines if needed." if overdue_tasks else "Maintain current sprint cadence.",
            "Break down large 'todo' tasks into subtasks to improve visibility and throughput.",
            "Ensure completed work moves promptly through 'In Review' to 'Done'.",
        ]
        return ProjectInsightsResponse(
            project_id=payload.project_id,
            project_name=project["name"],
            progress_summary=f"Project '{project['name']}' is {pct}% complete ({done_count}/{total} tasks done).",
            overdue_tasks=overdue_tasks,
            risks=risks,
            recommendations=recs,
            provider_used=provider.name,
        )

    safe_ctx = sanitize_project_context(project, tasks)
    system_prompt = (
        "You are TaskFlow Intelligence. Analyze the sanitized project data and return JSON with keys: "
        "progress_summary (string), risks (array of strings), recommendations (array of strings)."
    )
    data = provider.generate_json(system_prompt, json.dumps(safe_ctx))
    return ProjectInsightsResponse(
        project_id=payload.project_id,
        project_name=project["name"],
        progress_summary=str(data.get("progress_summary", f"{pct}% complete ({done_count}/{total} tasks).")),
        overdue_tasks=overdue_tasks,
        risks=[str(r) for r in data.get("risks", [])[:6]],
        recommendations=[str(r) for r in data.get("recommendations", [])[:6]],
        provider_used=provider.name,
    )


def answer_assistant_query(
    payload: AIAssistantRequest,
    user: dict,
    db: Database,
) -> AIAssistantResponse:
    """AI Feature 04: Natural language queries over projects, tasks, and productivity within RBAC."""
    settings = get_settings()
    provider = get_ai_provider(settings)
    check_and_record_ai_usage(db, str(user["_id"]), "assistant")

    role = user["role"]
    if payload.project_id:
        projects = [_verify_project_access(payload.project_id, user, db)]
    else:
        projects = _accessible_projects(user, db)

    pids = [str(p["_id"]) for p in projects]
    if role == UserRole.EMPLOYEE.value:
        tasks = list(db.tasks.find({"$or": [{"project_id": {"$in": pids}}, {"assignee_id": str(user["_id"])}]}))
        scope_note = "Scoped to your assigned tasks and projects."
    elif role == UserRole.PROJECT_MANAGER.value:
        tasks = list(db.tasks.find({"project_id": {"$in": pids}}))
        scope_note = "Scoped to projects you manage or participate in."
    else:
        tasks = list(db.tasks.find())
        scope_note = "Organization-wide Super Admin scope."

    now = datetime.now(timezone.utc)
    overdue = []
    done_cnt = 0
    for t in tasks:
        if t.get("status") == "done":
            done_cnt += 1
        elif t.get("due_date"):
            due = t["due_date"]
            if due.tzinfo is None:
                due = due.replace(tzinfo=timezone.utc)
            if due < now:
                overdue.append(t["title"])

    refs = [{"type": "project", "id": str(p["_id"]), "name": p["name"]} for p in projects[:5]]

    if isinstance(provider, MockRuleBasedProvider):
        q = payload.query.lower()
        if "overdue" in q or "risk" in q or "late" in q:
            answer = (
                f"Across your {len(projects)} accessible project(s), there are {len(overdue)} overdue task(s): "
                + (", ".join(overdue[:5]) if overdue else "none right now.")
            )
        elif "summary" in q or "progress" in q or "status" in q:
            pct = round((done_cnt / len(tasks)) * 100, 1) if tasks else 0.0
            answer = (
                f"Summary: {len(projects)} project(s), {len(tasks)} total task(s), "
                f"{done_cnt} completed ({pct}% completion rate), and {len(overdue)} overdue."
            )
        else:
            answer = (
                f"Based on your current workspace ({len(projects)} projects, {len(tasks)} tasks, "
                f"{done_cnt} done, {len(overdue)} overdue): I recommend prioritizing overdue or urgent tasks first. "
                "Ask about 'overdue tasks', 'project progress', or 'productivity summary' for targeted insights."
            )
        return AIAssistantResponse(
            answer=answer,
            referenced_entities=refs,
            scope_note=scope_note,
            provider_used=provider.name,
        )

    sanitized_projects = [
        sanitize_project_context(p, [t for t in tasks if t.get("project_id") == str(p["_id"])])
        for p in projects[:6]
    ]
    system_prompt = (
        "You are TaskFlow Intelligence Assistant. Answer the user's question concisely using ONLY the provided "
        "sanitized project/task context. Never invent data or claim to modify the database."
    )
    user_prompt = f"User Role: {role}\nQuestion: {sanitize_text(payload.query)}\nContext:\n{json.dumps(sanitized_projects)}"
    answer = provider.generate_text(system_prompt, user_prompt)

    return AIAssistantResponse(
        answer=answer,
        referenced_entities=refs,
        scope_note=scope_note,
        provider_used=provider.name,
    )
