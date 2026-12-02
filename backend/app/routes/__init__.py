"""
API routes package.
"""
from app.routes.ai_review import router as ai_review_router
from app.routes.analysis import router as analysis_router
from app.routes.auth import router as auth_router
from app.routes.docker_testing import router as docker_testing_router
from app.routes.projects import router as projects_router
from app.routes.uploads import router as uploads_router

__all__ = [
    "auth_router",
    "projects_router",
    "uploads_router",
    "analysis_router",
    "ai_review_router",
    "docker_testing_router",
]
