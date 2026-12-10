"""Initial demo data seeder for TaskFlow."""

import logging
from datetime import timedelta

from bson import ObjectId
from pymongo.database import Database

from app.core.config import get_settings
from app.core.security import UserRole, hash_password
from app.models.common import utcnow

logger = logging.getLogger(__name__)


def seed_demo_data(db: Database) -> None:
    """Populate initial enterprise demo data if the database has no users."""
    settings = get_settings()
    if not settings.SEED_DEMO_DATA:
        return
    if db.users.count_documents({}) > 0:
        return

    now = utcnow()
    logger.info("Seeding initial TaskFlow demo dataset...")

    
    # Departments - Idempotent seeding
    department_data = [
        {
            "name": "Engineering",
            "description": "Core platform, backend APIs, cloud infrastructure, and AI services.",
        },
        {
            "name": "Product Management",
            "description": "Product strategy, roadmaps, and enterprise customer delivery.",
        },
        {
            "name": "Design & UX",
            "description": "Design systems, user research, and SaaS interface architecture.",
        },
    ]

    department_ids = {}

    for department in department_data:
        db.departments.update_one(
            {"name": department["name"]},
            {
                "$setOnInsert": {
                    **department,
                    "head_id": None,
                    "created_at": now,
                    "updated_at": now,
                }
            },
            upsert=True,
        )

        existing = db.departments.find_one(
            {"name": department["name"]}
        )
        department_ids[department["name"]] = existing["_id"]

    eng_id = department_ids["Engineering"]
    prod_id = department_ids["Product Management"]
    design_id = department_ids["Design & UX"]

    # Users (1 Super Admin, 1 Project Manager, 3 Employees)
    admin_id = ObjectId()
    pm_id = ObjectId()
    emp1_id = ObjectId()
    emp2_id = ObjectId()
    emp3_id = ObjectId()

    demo_pw = hash_password("TaskFlow@2026")
    db.users.insert_many(
        [
            {
                "_id": admin_id,
                "full_name": "Elena Vance",
                "email": "admin@taskflow.io",
                "username": "elena.admin",
                "password_hash": demo_pw,
                "role": UserRole.SUPER_ADMIN.value,
                "status": "active",
                "department_id": str(eng_id),
                "job_title": "VP of Operations",
                "phone": "+1-555-0100",
                "avatar_color": "#4f46e5",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": pm_id,
                "full_name": "Marcus Chen",
                "email": "pm@taskflow.io",
                "username": "marcus.pm",
                "password_hash": demo_pw,
                "role": UserRole.PROJECT_MANAGER.value,
                "status": "active",
                "department_id": str(prod_id),
                "job_title": "Senior Project Manager",
                "phone": "+1-555-0101",
                "avatar_color": "#0891b2",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": emp1_id,
                "full_name": "Sophia Patel",
                "email": "sophia@taskflow.io",
                "username": "sophia.patel",
                "password_hash": demo_pw,
                "role": UserRole.EMPLOYEE.value,
                "status": "active",
                "department_id": str(eng_id),
                "job_title": "Senior Backend Engineer",
                "phone": "+1-555-0102",
                "avatar_color": "#059669",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": emp2_id,
                "full_name": "Liam O'Connor",
                "email": "liam@taskflow.io",
                "username": "liam.oconnor",
                "password_hash": demo_pw,
                "role": UserRole.EMPLOYEE.value,
                "status": "active",
                "department_id": str(design_id),
                "job_title": "Lead Product Designer",
                "phone": "+1-555-0103",
                "avatar_color": "#d97706",
                "created_at": now,
                "updated_at": now,
            },
            {
                "_id": emp3_id,
                "full_name": "Aria Kim",
                "email": "aria@taskflow.io",
                "username": "aria.kim",
                "password_hash": demo_pw,
                "role": UserRole.EMPLOYEE.value,
                "status": "active",
                "department_id": str(eng_id),
                "job_title": "QA & DevOps Engineer",
                "phone": "+1-555-0104",
                "avatar_color": "#7c3aed",
                "created_at": now,
                "updated_at": now,
            },
        ]
    )

    db.departments.update_one({"_id": eng_id}, {"$set": {"head_id": str(admin_id)}})
    db.departments.update_one({"_id": prod_id}, {"$set": {"head_id": str(pm_id)}})
    db.departments.update_one({"_id": design_id}, {"$set": {"head_id": str(emp2_id)}})

    # Projects
    proj1_id = ObjectId()
    proj2_id = ObjectId()
    db.projects.insert_many(
        [
            {
                "_id": proj1_id,
                "name": "Enterprise Cloud Migration",
                "description": "Migrate core microservices and MongoDB Atlas clusters to multi-region active-active architecture.",
                "status": "active",
                "department_id": str(eng_id),
                "manager_id": str(pm_id),
                "member_ids": [str(pm_id), str(emp1_id), str(emp3_id)],
                "start_date": now - timedelta(days=14),
                "end_date": now + timedelta(days=30),
                "milestones": [
                    {
                        "id": str(ObjectId()),
                        "title": "Cluster Provisioning & VPC Peering",
                        "description": "Set up MongoDB Atlas M30 cluster and private endpoints.",
                        "due_date": now + timedelta(days=7),
                        "completed": True,
                    },
                    {
                        "id": str(ObjectId()),
                        "title": "Zero-Downtime Cutover",
                        "description": "Switch production traffic with automated rollback.",
                        "due_date": now + timedelta(days=25),
                        "completed": False,
                    },
                ],
                "created_at": now - timedelta(days=14),
                "updated_at": now,
            },
            {
                "_id": proj2_id,
                "name": "Customer Portal v3.0",
                "description": "Redesign enterprise self-service portal with role-based analytics and AI workflows.",
                "status": "active",
                "department_id": str(design_id),
                "manager_id": str(pm_id),
                "member_ids": [str(pm_id), str(emp1_id), str(emp2_id)],
                "start_date": now - timedelta(days=7),
                "end_date": now + timedelta(days=45),
                "milestones": [
                    {
                        "id": str(ObjectId()),
                        "title": "Design System Tokens",
                        "description": "Finalize SaaS UI component library.",
                        "due_date": now + timedelta(days=10),
                        "completed": False,
                    }
                ],
                "created_at": now - timedelta(days=7),
                "updated_at": now,
            },
        ]
    )

    # Tasks
    t1, t2, t3, t4, t5 = ObjectId(), ObjectId(), ObjectId(), ObjectId(), ObjectId()
    db.tasks.insert_many(
        [
            {
                "_id": t1,
                "title": "Configure MongoDB Atlas Private Link",
                "description": "Establish secure TLS connection and IP allowlists for production cluster.",
                "project_id": str(proj1_id),
                "assignee_id": str(emp1_id),
                "created_by": str(pm_id),
                "status": "done",
                "priority": "high",
                "due_date": now - timedelta(days=2),
                "subtasks": [
                    {"id": str(ObjectId()), "title": "Create Atlas project", "completed": True},
                    {"id": str(ObjectId()), "title": "Verify connection pooling", "completed": True},
                ],
                "tags": ["infrastructure", "mongodb"],
                "created_at": now - timedelta(days=10),
                "updated_at": now - timedelta(days=2),
            },
            {
                "_id": t2,
                "title": "Implement JWT Refresh Token Rotation",
                "description": "Ensure short-lived access tokens and secure refresh token validation.",
                "project_id": str(proj1_id),
                "assignee_id": str(emp1_id),
                "created_by": str(pm_id),
                "status": "in_progress",
                "priority": "urgent",
                "due_date": now + timedelta(days=3),
                "subtasks": [
                    {"id": str(ObjectId()), "title": "Add refresh endpoint", "completed": True},
                    {"id": str(ObjectId()), "title": "Write security unit tests", "completed": False},
                ],
                "tags": ["security", "auth"],
                "created_at": now - timedelta(days=5),
                "updated_at": now,
            },
            {
                "_id": t3,
                "title": "Set up CI/CD Docker Security Scanning",
                "description": "Integrate automated container vulnerability checks before deployment.",
                "project_id": str(proj1_id),
                "assignee_id": str(emp3_id),
                "created_by": str(pm_id),
                "status": "todo",
                "priority": "high",
                "due_date": now - timedelta(days=1),  # intentionally overdue for Insights demo
                "subtasks": [],
                "tags": ["devops", "docker"],
                "created_at": now - timedelta(days=6),
                "updated_at": now - timedelta(days=1),
            },
            {
                "_id": t4,
                "title": "Design Executive Analytics Dashboard",
                "description": "Create responsive Chart.js layouts and KPI cards for Super Admin view.",
                "project_id": str(proj2_id),
                "assignee_id": str(emp2_id),
                "created_by": str(pm_id),
                "status": "in_review",
                "priority": "medium",
                "due_date": now + timedelta(days=5),
                "subtasks": [
                    {"id": str(ObjectId()), "title": "Wireframe KPI grid", "completed": True},
                    {"id": str(ObjectId()), "title": "Review color contrast", "completed": True},
                ],
                "tags": ["ui", "analytics"],
                "created_at": now - timedelta(days=4),
                "updated_at": now,
            },
            {
                "_id": t5,
                "title": "Build Kanban Drag-and-Drop Board",
                "description": "Allow smooth status transitions across To Do, In Progress, In Review, and Done.",
                "project_id": str(proj2_id),
                "assignee_id": str(emp1_id),
                "created_by": str(pm_id),
                "status": "todo",
                "priority": "medium",
                "due_date": now + timedelta(days=9),
                "subtasks": [],
                "tags": ["frontend", "kanban"],
                "created_at": now - timedelta(days=2),
                "updated_at": now,
            },
        ]
    )

    # Comments
    db.comments.insert_one(
        {
            "task_id": str(t2),
            "author_id": str(pm_id),
            "author_name": "Marcus Chen",
            "author_role": UserRole.PROJECT_MANAGER.value,
            "content": "Prioritize this before Friday's security audit.",
            "created_at": now - timedelta(hours=5),
        }
    )

    # Notifications
    db.notifications.insert_many(
        [
            {
                "user_id": str(emp1_id),
                "title": "New Task Assigned",
                "message": "Marcus Chen assigned you 'Implement JWT Refresh Token Rotation'.",
                "category": "task",
                "entity_type": "task",
                "entity_id": str(t2),
                "is_read": False,
                "created_at": now - timedelta(hours=4),
            },
            {
                "user_id": str(pm_id),
                "title": "Overdue Task Alert",
                "message": "'Set up CI/CD Docker Security Scanning' is past its due date.",
                "category": "alert",
                "entity_type": "task",
                "entity_id": str(t3),
                "is_read": False,
                "created_at": now - timedelta(hours=1),
            },
        ]
    )

    # Activity Logs
    db.activity_logs.insert_one(
        {
            "actor_id": str(admin_id),
            "actor_name": "Elena Vance",
            "action": "system_initialized",
            "entity_type": "system",
            "entity_id": "taskflow",
            "details": "TaskFlow enterprise workspace initialized with demo dataset.",
            "created_at": now,
        }
    )
