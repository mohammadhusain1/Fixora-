"""
Comprehensive Test Suite for FIXORA Authentication and User Management.
Tests:
- User registration (success, duplicates, case-insensitivity, validation)
- Password strength enforcement
- User login (success, invalid password, nonexistent email)
- JWT token generation, expiration, and tampering
- Current user profile endpoint (/auth/me) with valid, missing, invalid, and expired tokens
- Inactive user handling
- OpenAPI schema and Swagger BearerAuth documentation
"""
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings
from app.database.models import User
from app.security.authentication import create_access_token
from tests.conftest import TestingSessionLocal


# -------------------------------------------------------------------------
# Registration Tests
# -------------------------------------------------------------------------

def test_register_user_success(client: TestClient):
    """Verify successful user registration returns 201 Created and sanitized profile."""
    payload = {
        "full_name": "Alex Mercer",
        "email": "alex.mercer@example.com",
        "password": "SecurePassword123!",
    }
    response = client.post("/auth/register", json=payload)
    assert response.status_code == 201
    data = response.json()
    assert data["id"] is not None
    assert data["full_name"] == "Alex Mercer"
    assert data["email"] == "alex.mercer@example.com"
    assert data["is_active"] is True
    assert "created_at" in data
    assert "updated_at" in data
    # Ensure sensitive fields are never leaked
    assert "password" not in data
    assert "password_hash" not in data


def test_register_duplicate_email_rejected(client: TestClient):
    """Verify duplicate email registration is rejected with 400 Bad Request."""
    payload = {
        "full_name": "First User",
        "email": "duplicate@example.com",
        "password": "SecurePassword123!",
    }
    first_res = client.post("/auth/register", json=payload)
    assert first_res.status_code == 201

    duplicate_payload = {
        "full_name": "Second User",
        "email": "duplicate@example.com",
        "password": "AnotherPassword456@",
    }
    second_res = client.post("/auth/register", json=duplicate_payload)
    assert second_res.status_code == 400
    assert "already registered" in second_res.json()["detail"].lower()


def test_register_case_insensitive_email(client: TestClient):
    """Verify email uniqueness is case-insensitive (e.g. USER@ vs user@)."""
    payload1 = {
        "full_name": "User One",
        "email": "testcase@example.com",
        "password": "SecurePassword123!",
    }
    res1 = client.post("/auth/register", json=payload1)
    assert res1.status_code == 201

    payload2 = {
        "full_name": "User Two",
        "email": "TestCase@EXAMPLE.COM",
        "password": "SecurePassword123!",
    }
    res2 = client.post("/auth/register", json=payload2)
    assert res2.status_code == 400
    assert "already registered" in res2.json()["detail"].lower()


@pytest.mark.parametrize("weak_password, reason", [
    ("Short1!", "Password must be at least 8 characters long"),
    ("nouppercase123!", "at least one uppercase letter"),
    ("NOLOWERCASE123!", "at least one lowercase letter"),
    ("NoDigitsHere!!", "at least one digit"),
    ("NoSpecialChars123", "at least one special character"),
])
def test_register_weak_password_rejected(client: TestClient, weak_password: str, reason: str):
    """Verify weak passwords fail validation with informative 422 error messages."""
    payload = {
        "full_name": "Weak Pass User",
        "email": f"weak_{reason[:6].replace(' ', '')}@example.com",
        "password": weak_password,
    }
    response = client.post("/auth/register", json=payload)
    assert response.status_code == 422


def test_register_invalid_email_format(client: TestClient):
    """Verify malformed email formats are rejected with 422 Unprocessable Entity."""
    payload = {
        "full_name": "Invalid Email",
        "email": "not-an-email-address",
        "password": "SecurePassword123!",
    }
    response = client.post("/auth/register", json=payload)
    assert response.status_code == 422


# -------------------------------------------------------------------------
# Login Tests
# -------------------------------------------------------------------------

def test_login_success(client: TestClient):
    """Verify valid credentials return 200 OK with signed JWT access token."""
    # Register first
    client.post("/auth/register", json={
        "full_name": "Login User",
        "email": "login.user@example.com",
        "password": "SecurePassword123!",
    })

    # Perform login
    login_payload = {
        "email": "login.user@example.com",
        "password": "SecurePassword123!",
    }
    response = client.post("/auth/login", json=login_payload)
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert len(data["access_token"]) > 20
    assert data["token_type"].lower() == "bearer"


def test_login_incorrect_password(client: TestClient):
    """Verify wrong password returns 401 Unauthorized with generic error message."""
    client.post("/auth/register", json={
        "full_name": "Wrong Pass User",
        "email": "wrongpass@example.com",
        "password": "SecurePassword123!",
    })

    response = client.post("/auth/login", json={
        "email": "wrongpass@example.com",
        "password": "IncorrectPassword999!",
    })
    assert response.status_code == 401
    assert "Invalid email or password" in response.json()["detail"]
    assert response.headers.get("WWW-Authenticate") == "Bearer"


def test_login_nonexistent_email(client: TestClient):
    """Verify login with non-existent email returns 401 Unauthorized."""
    response = client.post("/auth/login", json={
        "email": "nonexistent@example.com",
        "password": "SecurePassword123!",
    })
    assert response.status_code == 401
    assert "Invalid email or password" in response.json()["detail"]


# -------------------------------------------------------------------------
# Profile & JWT Authentication Tests (/auth/me)
# -------------------------------------------------------------------------

def test_get_current_user_profile_success(client: TestClient):
    """Verify GET /auth/me returns the authenticated user's profile with valid token."""
    # 1. Register
    reg_res = client.post("/auth/register", json={
        "full_name": "Profile Owner",
        "email": "profile@example.com",
        "password": "SecurePassword123!",
    })
    assert reg_res.status_code == 201
    registered_id = reg_res.json()["id"]

    # 2. Login
    login_res = client.post("/auth/login", json={
        "email": "profile@example.com",
        "password": "SecurePassword123!",
    })
    token = login_res.json()["access_token"]

    # 3. Request profile with Bearer token
    headers = {"Authorization": f"Bearer {token}"}
    me_res = client.get("/auth/me", headers=headers)
    assert me_res.status_code == 200
    data = me_res.json()
    assert data["id"] == registered_id
    assert data["full_name"] == "Profile Owner"
    assert data["email"] == "profile@example.com"
    assert data["is_active"] is True
    assert "password_hash" not in data


def test_get_current_user_missing_token(client: TestClient):
    """Verify GET /auth/me without Authorization header returns 401 Unauthorized."""
    response = client.get("/auth/me")
    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


def test_get_current_user_invalid_token(client: TestClient):
    """Verify GET /auth/me with forged or invalid token returns 401 Unauthorized."""
    headers = {"Authorization": "Bearer invalid.fake.token"}
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 401
    assert "Could not validate credentials" in response.json()["detail"]


def test_get_current_user_expired_token(client: TestClient):
    """Verify expired token returns 401 Unauthorized with expiration message."""
    # Register user
    reg_res = client.post("/auth/register", json={
        "full_name": "Expired User",
        "email": "expired@example.com",
        "password": "SecurePassword123!",
    })
    user_id = reg_res.json()["id"]

    # Create token that expired 15 minutes ago
    expired_token = create_access_token(
        data={"sub": str(user_id), "email": "expired@example.com"},
        expires_delta=timedelta(minutes=-15),
    )

    headers = {"Authorization": f"Bearer {expired_token}"}
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 401
    assert "expired" in response.json()["detail"].lower()


def test_inactive_user_access_rejected(client: TestClient):
    """Verify deactivated accounts cannot access protected endpoints."""
    # Register user
    client.post("/auth/register", json={
        "full_name": "Inactive User",
        "email": "inactive@example.com",
        "password": "SecurePassword123!",
    })

    # Deactivate account in the test database
    db = TestingSessionLocal()
    user = db.query(User).filter(User.email == "inactive@example.com").first()
    user.is_active = False
    db.commit()
    user_id = user.id
    db.close()

    # Generate token
    token = create_access_token(data={"sub": str(user_id), "email": "inactive@example.com"})

    # Attempt to access profile
    headers = {"Authorization": f"Bearer {token}"}
    response = client.get("/auth/me", headers=headers)
    assert response.status_code == 403
    assert "inactive" in response.json()["detail"].lower()


# -------------------------------------------------------------------------
# OpenAPI & Swagger Documentation Tests
# -------------------------------------------------------------------------

def test_openapi_auth_endpoints_and_security(client: TestClient):
    """Verify OpenAPI schema publishes all auth routes and BearerAuth security scheme."""
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()

    paths = schema["paths"]
    assert "/auth/register" in paths
    assert "post" in paths["/auth/register"]
    assert "/auth/login" in paths
    assert "post" in paths["/auth/login"]
    assert "/auth/me" in paths
    assert "get" in paths["/auth/me"]

    # Verify BearerAuth security scheme in OpenAPI components
    components = schema.get("components", {})
    security_schemes = components.get("securitySchemes", {})
    assert "BearerAuth" in security_schemes
    scheme_def = security_schemes["BearerAuth"]
    assert scheme_def["type"] == "http"
    assert scheme_def["scheme"] == "bearer"

    # Verify /auth/me specifies BearerAuth security requirement
    me_security = paths["/auth/me"]["get"].get("security", [])
    assert any("BearerAuth" in sec for sec in me_security)
