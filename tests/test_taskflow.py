"""Comprehensive automated test suite for TaskFlow Enterprise API, RBAC, Real-Time, and AI."""

import os

os.environ["USE_MOCK_DB"] = "true"
os.environ["SEED_DEMO_DATA"] = "true"
os.environ["AI_ENABLED"] = "true"
os.environ["AI_PROVIDER"] = "mock"
os.environ["AI_MAX_REQUESTS_PER_USER_PER_HOUR"] = "20"

import pytest
from fastapi.testclient import TestClient

from app.ai.sanitizer import sanitize_text
from app.core.config import get_settings
from app.core.database import db_manager
from app.main import app


@pytest.fixture(scope="module")
def client():
    get_settings.cache_clear()
    db_manager.close()
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, identifier: str, password: str = "TaskFlow@2026") -> dict:
    resp = client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_health_and_security_headers(client: TestClient):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["database"] == "connected"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"


def test_role_login_redirects_and_strict_dashboard_isolation(client: TestClient):
    # Unauthenticated /dashboard redirects to /login
    anon = client.get("/dashboard", follow_redirects=False)
    assert anon.status_code == 302
    assert anon.headers["location"] == "/login"

    # Super Admin login -> /super-admin/dashboard
    sa = _login(client, "elena.admin")
    assert sa["redirect_url"] == "/super-admin/dashboard"
    sa_h = {"Authorization": f"Bearer {sa['access_token']}"}
    assert client.get("/super-admin/dashboard", headers=sa_h).status_code == 200
    assert client.get("/manager/dashboard", headers=sa_h).status_code == 403
    assert client.get("/employee/dashboard", headers=sa_h).status_code == 403
    assert client.get("/api/v1/analytics/super-admin", headers=sa_h).status_code == 200
    assert client.get("/api/v1/analytics/manager", headers=sa_h).status_code == 403
    assert client.get("/api/v1/analytics/employee", headers=sa_h).status_code == 403

    # Manager login -> /manager/dashboard
    pm = _login(client, "marcus.pm")
    assert pm["redirect_url"] == "/manager/dashboard"
    pm_h = {"Authorization": f"Bearer {pm['access_token']}"}
    assert client.get("/manager/dashboard", headers=pm_h).status_code == 200
    assert client.get("/super-admin/dashboard", headers=pm_h).status_code == 403
    assert client.get("/employee/dashboard", headers=pm_h).status_code == 403
    assert client.get("/api/v1/analytics/manager", headers=pm_h).status_code == 200
    assert client.get("/api/v1/analytics/super-admin", headers=pm_h).status_code == 403
    assert client.get("/api/v1/analytics/employee", headers=pm_h).status_code == 403

    # Employee login -> /employee/dashboard (blocked from admin/manager pages)
    emp = _login(client, "sophia.patel")
    assert emp["redirect_url"] == "/employee/dashboard"
    emp_h = {"Authorization": f"Bearer {emp['access_token']}"}
    assert client.get("/employee/dashboard", headers=emp_h).status_code == 200
    assert client.get("/super-admin/dashboard", headers=emp_h).status_code == 403
    assert client.get("/manager/dashboard", headers=emp_h).status_code == 403
    assert client.get("/employees", headers=emp_h).status_code == 403
    assert client.get("/departments", headers=emp_h).status_code == 403
    assert client.get("/analytics", headers=emp_h).status_code == 403
    assert client.get("/api/v1/analytics/employee", headers=emp_h).status_code == 200
    assert client.get("/api/v1/analytics/manager", headers=emp_h).status_code == 403


def test_auth_login_and_register_privilege_safety(client: TestClient):
    bad = client.post("/api/v1/auth/login", json={"identifier": "admin@taskflow.io", "password": "wrongpassword"})
    assert bad.status_code == 401

    reg = client.post(
        "/api/v1/auth/register",
        json={"full_name": "New Hire", "email": "newhire@taskflow.io", "password": "StrongPassword123"},
    )
    assert reg.status_code == 201
    assert reg.json()["user"]["role"] == "employee"
    assert reg.json()["redirect_url"] == "/employee/dashboard"


def test_employee_auto_credential_provisioning_and_rbac(client: TestClient):
    pm = _login(client, "pm@taskflow.io")
    pm_h = {"Authorization": f"Bearer {pm['access_token']}"}

    # PM cannot create Super Admin
    res = client.post(
        "/api/v1/users",
        json={"full_name": "Fake Admin", "email": "fakeadmin@taskflow.io", "password": "Password123", "role": "super_admin"},
        headers=pm_h,
    )
    assert res.status_code == 403

    # PM creates a new Employee with auto-generated username & password
    emp_res = client.post(
        "/api/v1/users",
        json={"full_name": "Alex Rivera", "email": "alex.rivera@taskflow.io", "role": "employee"},
        headers=pm_h,
    )
    assert emp_res.status_code == 201
    created = emp_res.json()
    assert created["username"] == "alex.rivera"
    assert created["generated_password"] and len(created["generated_password"]) >= 8

    # New employee logs in using auto-generated username & password
    new_login = _login(client, created["username"], created["generated_password"])
    assert new_login["redirect_url"] == "/employee/dashboard"


def test_login_page_clean_corporate_layout(client: TestClient):
    client.cookies.clear()
    resp = client.get("/login")
    assert resp.status_code == 200
    assert "Access is strictly governed by your assigned company role" not in resp.text
    assert "Access is restricted by your assigned company role" not in resp.text
    assert 'value=""' in resp.text


def test_project_assignment_visibility_and_realtime_websocket(client: TestClient):
    sa = _login(client, "admin@taskflow.io")
    sa_h = {"Authorization": f"Bearer {sa['access_token']}"}
    pm = _login(client, "pm@taskflow.io")
    pm_h = {"Authorization": f"Bearer {pm['access_token']}"}
    emp = _login(client, "aria@taskflow.io")
    emp_h = {"Authorization": f"Bearer {emp['access_token']}"}

    # Super Admin CANNOT assign a project directly to an Employee
    bad_proj = client.post(
        "/api/v1/projects",
        json={"name": "Invalid Direct Emp Project", "manager_id": pm["user"]["id"], "member_ids": [emp["user"]["id"]]},
        headers=sa_h,
    )
    assert bad_proj.status_code == 403

    # Super Admin assigns project ONLY to Manager -> Manager receives WebSocket event
    with client.websocket_connect(f"/api/v1/ws?token={pm['access_token']}") as ws:
        p_resp = client.post(
            "/api/v1/projects",
            json={
                "name": "Real-Time ERP Rollout",
                "status": "active",
                "manager_id": pm["user"]["id"],
            },
            headers=sa_h,
        )
        assert p_resp.status_code == 201
        pid = p_resp.json()["id"]

        ws_msg = ws.receive_json()
        assert ws_msg["event"] == "project_assigned"
        assert ws_msg["data"]["project_id"] == pid

    # Super Admin CANNOT assign a task directly to an Employee
    bad_task = client.post(
        "/api/v1/tasks",
        json={"title": "Direct Admin Task", "project_id": pid, "assignee_id": emp["user"]["id"]},
        headers=sa_h,
    )
    assert bad_task.status_code == 403

    # Manager assigns task to Employee -> Employee completes it -> Progress updates for Manager & Super Admin
    t_resp = client.post(
        "/api/v1/tasks",
        json={"title": "Configure ERP Module", "project_id": pid, "assignee_id": emp["user"]["id"], "priority": "high"},
        headers=pm_h,
    )
    assert t_resp.status_code == 201
    tid = t_resp.json()["id"]

    emp_projects = [p["id"] for p in client.get("/api/v1/projects", headers=emp_h).json()]
    assert pid in emp_projects

    done_resp = client.patch(f"/api/v1/tasks/{tid}", json={"status": "done"}, headers=emp_h)
    assert done_resp.status_code == 200

    pm_dash = client.get("/api/v1/analytics/manager", headers=pm_h).json()
    sa_dash = client.get("/api/v1/analytics/super-admin", headers=sa_h).json()
    assert pm_dash["kpis"]["assigned_projects"] >= 1
    assert len(pm_dash["employee_progress"]) >= 1
    assert len(sa_dash["employee_progress"]) >= 1


def test_ai_intelligence_features_and_security(client: TestClient):
    pm_auth = _login(client, "pm@taskflow.io")
    pm_headers = {"Authorization": f"Bearer {pm_auth['access_token']}"}

    tg = client.post("/api/v1/ai/task-generator", json={"title": "Implement MFA Security"}, headers=pm_headers)
    assert tg.status_code == 200
    assert tg.json()["requires_confirmation"] is True

    pp = client.post(
        "/api/v1/ai/project-planner",
        json={"project_name": "Zero Trust Rollout", "goal": "Enforce SSO and mTLS across services", "duration_weeks": 8},
        headers=pm_headers,
    )
    assert pp.status_code == 200
    assert pp.json()["requires_confirmation"] is True

    emp_auth = _login(client, "sophia@taskflow.io")
    emp_headers = {"Authorization": f"Bearer {emp_auth['access_token']}"}
    assert client.post(
        "/api/v1/ai/project-planner",
        json={"project_name": "Test", "goal": "Test goal here", "duration_weeks": 4},
        headers=emp_headers,
    ).status_code == 403

    projects = client.get("/api/v1/projects", headers=pm_headers).json()
    ins = client.post("/api/v1/ai/project-insights", json={"project_id": projects[0]["id"]}, headers=pm_headers)
    assert ins.status_code == 200

    ast = client.post("/api/v1/ai/assistant", json={"query": "Which tasks are overdue?"}, headers=pm_headers)
    assert ast.status_code == 200


def test_ai_sanitizer_redacts_pii():
    cleaned = sanitize_text("Contact john.doe@company.com or +1-555-123-4567 for access.")
    assert "john.doe@company.com" not in cleaned
    assert "555-123-4567" not in cleaned


def test_ai_disabled_graceful_response(client: TestClient, monkeypatch):
    pm_auth = _login(client, "pm@taskflow.io")
    pm_headers = {"Authorization": f"Bearer {pm_auth['access_token']}"}

    monkeypatch.setenv("AI_ENABLED", "false")
    get_settings.cache_clear()
    resp = client.post("/api/v1/ai/assistant", json={"query": "Status?"}, headers=pm_headers)
    assert resp.status_code == 503

    monkeypatch.setenv("AI_ENABLED", "true")
    get_settings.cache_clear()


def test_persistent_disk_store_survives_restart(tmp_path):
    from app.core.persistent_store import PersistentMongoClient

    db_file = tmp_path / "taskflow_persist_test.json"
    c1 = PersistentMongoClient(db_file)
    db1 = c1["taskflow_test"]
    db1.users.insert_one({"email": "persist@taskflow.io", "role": "project_manager"})
    db1.projects.insert_one({"name": "Long-Term Project", "status": "active"})
    c1.close()

    # Simulate full application restart with a fresh client
    c2 = PersistentMongoClient(db_file)
    db2 = c2["taskflow_test"]
    assert db2.users.find_one({"email": "persist@taskflow.io"}) is not None
    assert db2.projects.find_one({"name": "Long-Term Project"}) is not None
    c2.close()


def test_super_admin_history_and_backup_endpoints(client: TestClient):
    sa = _login(client, "admin@taskflow.io")
    sa_h = {"Authorization": f"Bearer {sa['access_token']}"}
    pm = _login(client, "pm@taskflow.io")
    pm_h = {"Authorization": f"Bearer {pm['access_token']}"}

    # Only Super Admin can access history & backup
    assert client.get("/api/v1/analytics/history", headers=pm_h).status_code == 403
    assert client.post("/api/v1/analytics/backup", headers=pm_h).status_code == 403

    hist = client.get("/api/v1/analytics/history", headers=sa_h)
    assert hist.status_code == 200
    assert hist.json()["total_projects_created"] >= 1
    assert len(hist.json()["project_history"]) >= 1

    bkp = client.post("/api/v1/analytics/backup", headers=sa_h)
    assert bkp.status_code == 200
    assert bkp.json()["filename"].startswith("taskflow_backup_")

    lst = client.get("/api/v1/analytics/backups", headers=sa_h)
    assert lst.status_code == 200
    assert any(b["filename"] == bkp.json()["filename"] for b in lst.json())


def test_role_scoped_activity_history_on_all_dashboards(client: TestClient):
    sa = _login(client, "admin@taskflow.io")
    pm = _login(client, "pm@taskflow.io")
    emp = _login(client, "sophia@taskflow.io")

    for url, auth in [
        ("/super-admin/dashboard", sa),
        ("/manager/dashboard", pm),
        ("/employee/dashboard", emp),
    ]:
        h = {"Authorization": f"Bearer {auth['access_token']}"}
        page = client.get(url, headers=h)
        assert page.status_code == 200
        assert 'id="dashboardHistorySection"' not in page.text
        assert "Complete Project &amp; Assignment History" not in page.text

        hist = client.get("/api/v1/analytics/activity-history", headers=h)
        assert hist.status_code == 200
        assert "activities" in hist.json()
        assert "projects" in hist.json()

        hist_page = client.get("/history", headers=h)
        assert hist_page.status_code == 200
        assert "Project Assignment &amp; Progress History" in hist_page.text
