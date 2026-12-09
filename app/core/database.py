"""MongoDB Atlas connection manager, index setup, and database dependency."""

import logging
from typing import Optional

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages the PyMongo client lifecycle and collection indexes."""

    def __init__(self) -> None:
        self._client: Optional[MongoClient] = None
        self._db: Optional[Database] = None

    def connect(self) -> Database:
        """Connect to MongoDB Atlas (or mongomock in local test/mock mode)."""
        if self._db is not None:
            return self._db

        settings = get_settings()
        if settings.USE_MOCK_DB:
            import mongomock

            logger.warning("Using ephemeral mongomock database (USE_MOCK_DB=true).")
            self._client = mongomock.MongoClient()
            self._db = self._client[settings.MONGODB_DB_NAME]
            self._ensure_indexes(self._db)
            return self._db

        has_real_atlas_uri = bool(settings.MONGODB_URI) and "<cluster>" not in settings.MONGODB_URI
        if not has_real_atlas_uri or settings.USE_LOCAL_PERSISTENT_DB:
            from app.core.persistent_store import PersistentMongoClient

            logger.info("Using permanent disk-persisted database at '%s'.", settings.LOCAL_DB_PATH)
            self._client = PersistentMongoClient(settings.LOCAL_DB_PATH)
            self._db = self._client[settings.MONGODB_DB_NAME]
            self._ensure_indexes(self._db)
            return self._db

        self._client = MongoClient(
            settings.MONGODB_URI,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            maxPoolSize=50,
            minPoolSize=5,
            retryWrites=True,
        )
        # Verify connectivity early
        self._client.admin.command("ping")
        self._db = self._client[settings.MONGODB_DB_NAME]
        self._ensure_indexes(self._db)
        logger.info("Connected to MongoDB database '%s'.", settings.MONGODB_DB_NAME)
        return self._db

    def _ensure_indexes(self, db: Database) -> None:
        """Create required indexes idempotently."""
        try:
            db.users.create_index([("email", ASCENDING)], unique=True)
            db.users.create_index([("username", ASCENDING)], unique=True, sparse=True)
            db.users.create_index([("role", ASCENDING), ("status", ASCENDING)])
            db.users.create_index([("department_id", ASCENDING)])

            db.departments.create_index([("name", ASCENDING)], unique=True)

            db.projects.create_index([("status", ASCENDING)])
            db.projects.create_index([("manager_id", ASCENDING)])
            db.projects.create_index([("member_ids", ASCENDING)])

            db.tasks.create_index([("project_id", ASCENDING), ("status", ASCENDING)])
            db.tasks.create_index([("assignee_id", ASCENDING), ("status", ASCENDING)])
            db.tasks.create_index([("due_date", ASCENDING)])

            db.comments.create_index([("task_id", ASCENDING), ("created_at", DESCENDING)])
            db.notifications.create_index([("user_id", ASCENDING), ("is_read", ASCENDING), ("created_at", DESCENDING)])
            db.activity_logs.create_index([("entity_type", ASCENDING), ("entity_id", ASCENDING), ("created_at", DESCENDING)])
            db.ai_usage_logs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
        except PyMongoError as exc:
            logger.error("Failed to create MongoDB indexes: %s", exc)

    def ping(self) -> bool:
        """Check database connectivity."""
        try:
            db = self.connect()
            db.command("ping")
            return True
        except Exception:
            return False

    def close(self) -> None:
        """Close the MongoDB client."""
        if self._client is not None:
            self._client.close()
            self._client = None
            self._db = None


db_manager = DatabaseManager()


def get_db() -> Database:
    """FastAPI dependency returning the active PyMongo Database."""
    return db_manager.connect()
