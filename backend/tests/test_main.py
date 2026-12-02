"""
Automated tests for FIXORA API backend foundation.
Tests GET /, GET /health, /docs, and OpenAPI specification.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.config import settings


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def test_welcome_endpoint(client):
    """Verify GET / returns 200 OK and expected welcome payload."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["project"] == settings.PROJECT_NAME
    assert "Welcome to FIXORA API" in data["message"]
    assert data["docs_url"] == "/docs"
    assert data["health_url"] == "/health"


def test_health_check_endpoint(client):
    """Verify GET /health returns 200 OK, healthy status, and database connection."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["app"] == settings.PROJECT_NAME
    assert data["database"] == "connected"


def test_swagger_docs_endpoint(client):
    """Verify GET /docs returns 200 OK (Swagger UI HTML)."""
    response = client.get("/docs")
    assert response.status_code == 200
    assert "swagger-ui" in response.text.lower() or "html" in response.headers.get("content-type", "")


def test_openapi_schema(client):
    """Verify OpenAPI schema returns 200 and matches application title."""
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == "FIXORA API"
    assert "/health" in schema["paths"]
    assert "/" in schema["paths"]
