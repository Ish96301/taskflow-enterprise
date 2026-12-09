# TaskFlow – Enterprise Team Project & Task Management System

TaskFlow is a full-stack, commercial-grade Enterprise SaaS project and task management platform built with **FastAPI**, **MongoDB Atlas (PyMongo)**, **Jinja2**, **Chart.js**, and **TaskFlow Intelligence** (a provider-agnostic, RBAC-enforced AI layer).

## Key Features

### Core Enterprise Modules
- **Authentication & RBAC**: JWT access/refresh tokens, `bcrypt` password hashing, and three distinct roles (`super_admin`, `project_manager`, `employee`).
- **Role-Aware Dashboards**: Organization-wide KPIs for Super Admins, project/team metrics for Project Managers, and personal workload views for Employees.
- **Projects & Milestones**: Full lifecycle management, progress tracking, and milestone planning.
- **Tasks & Kanban Board**: Status transitions (`todo`, `in_progress`, `in_review`, `done`), priorities, subtasks, overdue detection, comments, and activity logs.
- **Employees & Departments**: Directory, role assignment, department heads, and member counts.
- **Notification Center**: Real-time unread badges, task assignment alerts, and comment notifications.
- **Reports & Analytics**: Interactive Chart.js visualizations and downloadable CSV task reports.

### TaskFlow Intelligence (AI Module)
Isolated under `app/ai/` with a configurable `AIProvider` abstraction (`openai_compatible`, `gemini`, `anthropic`, or offline `mock`):
1. **AI Task Generator** (`/api/v1/ai/task-generator`): Generates descriptions, subtasks, priority, and deadline suggestions with mandatory user review before saving.
2. **AI Project Planner** (`/api/v1/ai/project-planner`): Generates project summaries, milestones, and task structures for Manager/Admin approval.
3. **AI Project Insights** (`/api/v1/ai/project-insights`): Summarizes progress, highlights overdue tasks/risks, and suggests productivity improvements.
4. **AI Assistant** (`/api/v1/ai/assistant`): Natural language workspace queries strictly scoped to the user's RBAC permissions.

### AI Security Controls
- API keys stored exclusively in environment variables (never exposed to frontend).
- PII sanitizer (`app/ai/sanitizer.py`) strips emails and phone numbers before external LLM calls.
- Per-user hourly rate limiting (`AI_MAX_REQUESTS_PER_USER_PER_HOUR`) backed by MongoDB.
- Graceful timeout/error handling and global `AI_ENABLED=false` kill switch.
- AI never executes direct database writes.

## Quick Start (Local Development)

1. Copy `.env.example` to `.env` and configure `MONGODB_URI` (or set `USE_MOCK_DB=true` for local in-memory testing) and `AI_PROVIDER` (`mock` for offline demo, or `openai_compatible` / `gemini` / `anthropic` with `AI_API_KEY`).
2. Install dependencies and run:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload
   ```
3. Open `http://localhost:8000/login` (or Swagger API docs at `http://localhost:8000/docs`).

### Demo Accounts (Seeded when `SEED_DEMO_DATA=true`)
- **Super Admin**: `admin@taskflow.io` / `TaskFlow@2026`
- **Project Manager**: `pm@taskflow.io` / `TaskFlow@2026`
- **Employee**: `sophia@taskflow.io` / `TaskFlow@2026`

## Running Automated Tests

```bash
.venv\Scripts\pytest -v
```

## Docker Deployment

```bash
docker compose up --build -d
```
