"""
FIXORA API - Main Application Entrypoint
AI-Powered Web Debugging Platform
"""
from contextlib import asynccontextmanager
import logging
from typing import Any, Dict

from fastapi import Depends, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import Base, engine, get_db
# Ensure models are loaded into Base metadata before schema creation
import app.database.models  # noqa: F401
from app.routes.auth import router as auth_router
from app.routes.projects import router as projects_router
from app.routes.uploads import router as uploads_router
from app.routes.analysis import router as analysis_router
from app.routes.ai_review import router as ai_review_router
from app.routes.docker_testing import router as docker_testing_router

# Configure application logging
logging.basicConfig(
    level=logging.INFO if not settings.DEBUG else logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("fixora.backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manage application lifecycle events (startup and shutdown).
    Creates database schema metadata on startup.
    """
    logger.info("Initializing database schema...")
    try:
        Base.metadata.create_all(bind=engine)
        # SQLite schema migration for newly added columns in existing tables
        with engine.begin() as conn:
            result = conn.execute(text("PRAGMA table_info(ai_fix_suggestions)")).fetchall()
            existing_cols = {row[1] for row in result}
            if existing_cols:
                if "reviewed_by" not in existing_cols:
                    conn.execute(text("ALTER TABLE ai_fix_suggestions ADD COLUMN reviewed_by INTEGER REFERENCES users(id)"))
                if "reviewed_at" not in existing_cols:
                    conn.execute(text("ALTER TABLE ai_fix_suggestions ADD COLUMN reviewed_at DATETIME"))
                if "rejection_reason" not in existing_cols:
                    conn.execute(text("ALTER TABLE ai_fix_suggestions ADD COLUMN rejection_reason TEXT"))
                if "applied_at" not in existing_cols:
                    conn.execute(text("ALTER TABLE ai_fix_suggestions ADD COLUMN applied_at DATETIME"))
        logger.info("Database schema initialized.")
    except Exception as exc:
        logger.error("Failed to initialize database: %s", exc, exc_info=True)
    yield
    logger.info("Shutting down FIXORA API...")


# Initialize FastAPI application with Swagger documentation at /docs
openapi_tags = [
    {
        "name": "General",
        "description": "General system information and welcome endpoints.",
    },
    {
        "name": "Health",
        "description": "Service health probes and database connectivity verification.",
    },
    {
        "name": "Authentication",
        "description": "User registration, authentication (JWT access tokens), and profile management.",
    },
    {
        "name": "Projects",
        "description": "Project workspace management: create, read, search, update, and delete projects.",
    },
    {
        "name": "Uploads",
        "description": "Project archive uploads, secure extraction, file listings, and upload history.",
    },
    {
        "name": "Analysis",
        "description": "Static code analysis engine powered by AST, Ruff, and Bandit. Generates bug reports and metrics.",
    },
    {
        "name": "AI Fix Suggestions",
        "description": "AI-powered root-cause analysis, bug explanations, developer review/approval workflow, and safe workspace patching.",
    },
    {
        "name": "Docker Sandbox Testing",
        "description": "Isolated containerized test execution, comparative fix verification (Baseline vs Patched), and regression detection.",
    },
]

app = FastAPI(
    title=settings.PROJECT_NAME,
    description=settings.DESCRIPTION,
    version=settings.VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    openapi_tags=openapi_tags,
    lifespan=lifespan,
)

# Configure Cross-Origin Resource Sharing (CORS) for local React development server
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register modular API routers
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(uploads_router)
app.include_router(analysis_router)
app.include_router(ai_review_router)
app.include_router(docker_testing_router)


@app.get(
    "/",
    status_code=status.HTTP_200_OK,
    tags=["General"],
    summary="Root Welcome Endpoint",
)
def read_root() -> Dict[str, Any]:
    """
    Root welcome endpoint for FIXORA API.
    Provides project info, version, and links to interactive API documentation.
    """
    return {
        "project": settings.PROJECT_NAME,
        "message": "Welcome to FIXORA API - AI-Powered Web Debugging Platform",
        "version": settings.VERSION,
        "docs_url": "/docs",
        "health_url": "/health",
    }


@app.get(
    "/health",
    status_code=status.HTTP_200_OK,
    tags=["Health"],
    summary="System Health & Database Connectivity Check",
)
def health_check(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Health check endpoint verifying backend service status and database connectivity.
    """
    database_status = "connected"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("Database health check probe failed: %s", exc)
        database_status = f"unhealthy: {str(exc)}"

    return {
        "status": "healthy" if database_status == "connected" else "degraded",
        "app": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "database": database_status,
    }
