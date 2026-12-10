
"""TaskFlow FastAPI application entry point with strict server-side RBAC and WebSockets."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterable, Optional

from bson import ObjectId
from fastapi import (
    FastAPI,
    Request,
    WebSocket,
    WebSocketDisconnect,
    Depends,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pymongo.database import Database

from app.api.v1 import (
    ai,
    analytics,
    auth,
    comments,
    departments,
    health,
    notifications,
    projects,
    tasks,
    users,
)
from app.core.config import get_settings
from app.core.database import db_manager, get_db
from app.core.realtime import realtime_manager
from app.core.security import (
    UserRole,
    decode_token,
    get_optional_user_from_request,
    role_dashboard_url,
)
from app.services.seed_service import seed_demo_data

logger = logging.getLogger(__name__)


BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database connection and seed demo data on startup."""

    db = db_manager.connect()

    try:
        seed_demo_data(db)
        logger.info("TaskFlow database initialized successfully.")
        yield
    finally:
        db_manager.close()


settings = get_settings()

app = FastAPI(
    title="TaskFlow Enterprise API",
    description=(
        "Enterprise Team Project & Task Management System "
        "with TaskFlow Intelligence AI."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Attach baseline HTTP security headers."""

    response = await call_next(request)

    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    return response


STATIC_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static",
)

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

API_PREFIX = "/api/v1"

app.include_router(health.router, prefix=API_PREFIX)
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(users.router, prefix=API_PREFIX)
app.include_router(departments.router, prefix=API_PREFIX)
app.include_router(projects.router, prefix=API_PREFIX)
app.include_router(tasks.router, prefix=API_PREFIX)
app.include_router(notifications.router, prefix=API_PREFIX)
app.include_router(comments.router, prefix=API_PREFIX)
app.include_router(analytics.router, prefix=API_PREFIX)
app.include_router(ai.router, prefix=API_PREFIX)


@app.websocket("/api/v1/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: str = "",
):
    """Authenticated WebSocket stream for real-time updates."""

    raw_token = (
        token
        or websocket.cookies.get("taskflow_access_token", "")
    )

    if not raw_token:
        logger.warning("WebSocket rejected: authentication token missing.")
        await websocket.close(code=1008)
        return

    user_id = None

    try:
        # Validate JWT access token.
        payload = decode_token(
            raw_token,
            expected_type="access",
        )

        user_id = str(payload.get("sub", ""))

        if not ObjectId.is_valid(user_id):
            logger.warning("WebSocket rejected: invalid user identifier.")
            await websocket.close(code=1008)
            return

        # Verify the user against the database.
        db = db_manager.connect()

        user = db.users.find_one(
            {
                "_id": ObjectId(user_id),
                "status": "active",
            }
        )

        if not user:
            logger.warning(
                "WebSocket rejected: user is missing or inactive."
            )
            await websocket.close(code=1008)
            return

        # Connect authenticated user.
        await realtime_manager.connect(
            user_id,
            websocket,
        )

        logger.info(
            "WebSocket authenticated successfully for user %s.",
            user_id,
        )

        # Keep connection alive.
        while True:
            await websocket.receive_text()

    except WebSocketDisconnect:
        logger.info(
            "WebSocket disconnected for user %s.",
            user_id or "unknown",
        )

    except Exception:
        logger.exception(
            "WebSocket connection failed for user %s.",
            user_id or "unknown",
        )

        # Avoid attempting to close an already accepted connection
        # with an authentication rejection code.
        try:
            await websocket.close(code=1011)
        except Exception:
            pass

    finally:
        if user_id:
            realtime_manager.disconnect(
                user_id,
                websocket,
            )



def _authorize_page(request: Request, db: Database, allowed_roles: Iterable[UserRole] | None = None):
    """Enforce server-side authentication and strict role checks for HTML routes."""
    user = get_optional_user_from_request(request, db)
    if not user:
        return None, RedirectResponse(url="/login", status_code=302)
    if allowed_roles is not None:
        allowed_values = {r.value for r in allowed_roles}
        if user.get("role") not in allowed_values:
            return user, templates.TemplateResponse(
                request,
                "403.html",
                {
                    "title": "Access Denied",
                    "user_role": user.get("role", ""),
                    "home_url": role_dashboard_url(user.get("role", "")),
                },
                status_code=403,
            )
    return user, None


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def page_login(request: Request, db: Database = Depends(get_db)):
    user = get_optional_user_from_request(request, db)
    if user:
        return RedirectResponse(url=role_dashboard_url(user["role"]), status_code=302)
    return templates.TemplateResponse(request, "login.html", {"page": "login"})


@app.get("/", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
def page_dashboard_redirect(request: Request, db: Database = Depends(get_db)):
    user = get_optional_user_from_request(request, db)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    return RedirectResponse(url=role_dashboard_url(user["role"]), status_code=302)


@app.get("/super-admin/dashboard", response_class=HTMLResponse, include_in_schema=False)
def page_super_admin_dashboard(request: Request, db: Database = Depends(get_db)):
    user, guard = _authorize_page(request, db, [UserRole.SUPER_ADMIN])
    if guard:
        return guard
    return templates.TemplateResponse(
        request,
        "super_admin_dashboard.html",
        {"page": "dashboard", "title": "Super Admin Dashboard"},
    )


@app.get("/manager/dashboard", response_class=HTMLResponse, include_in_schema=False)
def page_manager_dashboard(request: Request, db: Database = Depends(get_db)):
    user, guard = _authorize_page(request, db, [UserRole.PROJECT_MANAGER])
    if guard:
        return guard
    return templates.TemplateResponse(
        request,
        "manager_dashboard.html",
        {"page": "dashboard", "title": "Manager Dashboard"},
    )


@app.get("/employee/dashboard", response_class=HTMLResponse, include_in_schema=False)
def page_employee_dashboard(request: Request, db: Database = Depends(get_db)):
    user, guard = _authorize_page(request, db, [UserRole.EMPLOYEE])
    if guard:
        return guard
    return templates.TemplateResponse(
        request,
        "employee_dashboard.html",
        {"page": "dashboard", "title": "Employee Dashboard"},
    )


@app.get("/projects", response_class=HTMLResponse, include_in_schema=False)
def page_projects(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db)
    if guard:
        return guard
    return templates.TemplateResponse(request, "projects.html", {"page": "projects", "title": "Projects"})


@app.get("/projects/{project_id}", response_class=HTMLResponse, include_in_schema=False)
def page_project_detail(request: Request, project_id: str, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db)
    if guard:
        return guard
    return templates.TemplateResponse(
        request,
        "project_detail.html",
        {"page": "projects", "title": "Project Workspace", "project_id": project_id},
    )


@app.get("/tasks", response_class=HTMLResponse, include_in_schema=False)
def page_tasks(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db)
    if guard:
        return guard
    return templates.TemplateResponse(request, "tasks.html", {"page": "tasks", "title": "Tasks & Kanban"})


@app.get("/history", response_class=HTMLResponse, include_in_schema=False)
def page_history(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db)
    if guard:
        return guard
    return templates.TemplateResponse(request, "history.html", {"page": "history", "title": "Project History"})


@app.get("/employees", response_class=HTMLResponse, include_in_schema=False)
def page_employees(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db, [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER])
    if guard:
        return guard
    return templates.TemplateResponse(request, "employees.html", {"page": "employees", "title": "Employees"})


@app.get("/departments", response_class=HTMLResponse, include_in_schema=False)
def page_departments(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db, [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER])
    if guard:
        return guard
    return templates.TemplateResponse(request, "departments.html", {"page": "departments", "title": "Departments"})


@app.get("/analytics", response_class=HTMLResponse, include_in_schema=False)
def page_analytics(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db, [UserRole.SUPER_ADMIN, UserRole.PROJECT_MANAGER])
    if guard:
        return guard
    return templates.TemplateResponse(request, "analytics.html", {"page": "analytics", "title": "Reports & Analytics"})


@app.get("/ai-assistant", response_class=HTMLResponse, include_in_schema=False)
def page_ai_assistant(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db)
    if guard:
        return guard
    return templates.TemplateResponse(request, "ai_assistant.html", {"page": "ai", "title": "TaskFlow Intelligence"})


@app.get("/settings", response_class=HTMLResponse, include_in_schema=False)
def page_settings(request: Request, db: Database = Depends(get_db)):
    _, guard = _authorize_page(request, db)
    if guard:
        return guard
    return templates.TemplateResponse(request, "settings.html", {"page": "settings", "title": "Profile & Settings"})
