"""
Application Configuration Module for FIXORA API.
Reads configuration from environment variables with fallback defaults.
"""
from typing import List, Optional, Union
import json
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application Settings schema.
    Supports .env file loading and overrides via environment variables.
    """
    PROJECT_NAME: str = "FIXORA API"
    VERSION: str = "0.1.0"
    DESCRIPTION: str = "AI-Powered Web Debugging Platform - Automated bug detection, root-cause analysis, and fix generation."
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # Server binding
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Database Configuration (SQLite default with configurable URL)
    DATABASE_URL: str = "sqlite:///./fixora.db"

    # Authentication & JWT Configuration
    JWT_SECRET_KEY: str = "fixora-secure-development-jwt-secret-key-min-32-chars-long"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Upload & Storage Configuration
    STORAGE_DIR: str = "storage"
    MAX_UPLOAD_SIZE_BYTES: int = 50 * 1024 * 1024       # 50 MB
    MAX_EXTRACTED_SIZE_BYTES: int = 200 * 1024 * 1024   # 200 MB
    MAX_EXTRACTED_FILE_COUNT: int = 2000                # 2,000 files

    # AI Bug Explanation & Fix Suggestion Configuration
    AI_API_KEY: Optional[str] = None
    AI_PROVIDER: str = "gemini"                         # e.g. gemini, openai
    AI_MODEL: str = "gemini-1.5-flash"
    AI_BASE_URL: Optional[str] = None
    AI_TIMEOUT_SECONDS: int = 30
    AI_MAX_TOKENS: int = 1500
    AI_MAX_BUGS_PER_REVIEW: int = 10

    # Docker Sandbox Execution Configuration (Step 8)
    DOCKER_TIMEOUT_SECONDS: int = 60                    # Max execution time per test run
    DOCKER_MEM_LIMIT: str = "512m"                      # Memory ceiling (512 MB)
    DOCKER_NANO_CPUS: int = 1_000_000_000               # Max 1.0 CPU
    DOCKER_PIDS_LIMIT: int = 128                        # Max process/thread count
    DOCKER_MAX_OUTPUT_BYTES: int = 1024 * 1024          # Max 1 MB captured stdout/stderr
    DOCKER_MAX_CONCURRENT_RUNS: int = 5                 # Max parallel sandboxes
    DOCKER_IMAGE_PYTHON: str = "python:3.11-slim"       # Trusted pinned Python runtime
    DOCKER_IMAGE_NODE: str = "node:20-alpine"           # Trusted pinned Node.js runtime
    DOCKER_IMAGE_JAVA: str = "eclipse-temurin:17-jdk-alpine" # Trusted pinned Java runtime

    # CORS configuration for local React / Vite frontend development
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                try:
                    parsed = json.loads(v)
                    if isinstance(parsed, list):
                        return [str(item).strip() for item in parsed if item]
                except Exception:
                    pass
            # Split comma-separated string
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )


settings = Settings()
