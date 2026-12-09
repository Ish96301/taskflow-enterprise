"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized settings for TaskFlow backend, database, auth, and AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    APP_NAME: str = "TaskFlow"
    APP_ENV: str = "development"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    CORS_ORIGINS: str = "http://localhost:8000,http://127.0.0.1:8000"

    # MongoDB Atlas & Persistent Local Storage
    MONGODB_URI: str = ""
    MONGODB_DB_NAME: str = "taskflow"
    USE_MOCK_DB: bool = False
    USE_LOCAL_PERSISTENT_DB: bool = True
    LOCAL_DB_PATH: str = "data/taskflow_db.json"
    SEED_DEMO_DATA: bool = True

    # Security & JWT
    JWT_SECRET_KEY: str = Field(
        default="dev-insecure-secret-change-in-production-min-32-chars",
        min_length=16,
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # AI Module - TaskFlow Intelligence
    AI_ENABLED: bool = True
    AI_PROVIDER: str = "openai_compatible"
    AI_API_KEY: str = ""
    AI_MODEL: str = "gpt-4o-mini"
    AI_BASE_URL: str = "https://api.openai.com/v1"
    AI_TIMEOUT_SECONDS: int = 30
    AI_MAX_REQUESTS_PER_USER_PER_HOUR: int = 30

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
