"""
Comprehensive Test Suite for FIXORA Project Management.
Tests:
1. Create project successfully.
2. Get all projects.
3. Get project by ID.
4. Update project successfully.
5. Delete project successfully.
6. Access projects without authentication (401).
7. Try accessing another user's project (404).
8. Search projects by name (case-insensitive search).
9. Invalid project ID (404).
10. Empty project list (empty list [] returned).
11. Update another user's project rejected (404).
12. Delete another user's project rejected (404).
13. Input validation errors on project creation (422).
"""
import pytest
from fastapi.testclient import TestClient
from tests.conftest import TestingSessionLocal


def create_authenticated_user(client: TestClient, email: str = "user@example.com") -> dict:
    """Helper fixture to register a user, log in, and return authorization headers."""
    password = "SecurePassword123!"
    client.post("/auth/register", json={
        "full_name": "Test User",
        "email": email,
        "password": password,
    })
    login_res = client.post("/auth/login", json={
        "email": email,
        "password": password,
    })
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# -------------------------------------------------------------------------
# Test Cases
# -------------------------------------------------------------------------

def test_create_project_success(client: TestClient):
    """1. Verify authenticated user can successfully create a project."""
    headers = create_authenticated_user(client, "creator@example.com")
    payload = {
        "name": "E-Commerce Debugger",
        "description": "Debugging backend payment issues",
        "programming_language": "Python",
    }
    response = client.post("/projects/", json=payload, headers=headers)
    assert response.status_code == 201
    data = response.json()
    assert data["id"] is not None
    assert data["name"] == "E-Commerce Debugger"
    assert data["description"] == "Debugging backend payment issues"
    assert data["programming_language"] == "Python"
    assert data["status"] == "active"
    assert data["user_id"] is not None
    assert "created_at" in data
    assert "updated_at" in data


def test_create_project_default_programming_language(client: TestClient):
    """Verify programming language defaults to Python when omitted or blank."""
    headers = create_authenticated_user(client, "default_lang@example.com")
    payload = {
        "name": "Default Lang Project",
    }
    response = client.post("/projects/", json=payload, headers=headers)
    assert response.status_code == 201
    data = response.json()
    assert data["programming_language"] == "Python"


def test_create_project_validation_failure(client: TestClient):
    """Verify invalid payloads (empty or whitespace name) fail with 422."""
    headers = create_authenticated_user(client, "validator@example.com")
    # Empty name
    res1 = client.post("/projects/", json={"name": ""}, headers=headers)
    assert res1.status_code == 422

    # Whitespace only name
    res2 = client.post("/projects/", json={"name": "   "}, headers=headers)
    assert res2.status_code == 422


def test_get_all_projects_empty_list(client: TestClient):
    """10. Verify empty list is returned if the user has created no projects."""
    headers = create_authenticated_user(client, "noprojects@example.com")
    response = client.get("/projects/", headers=headers)
    assert response.status_code == 200
    assert response.json() == []


def test_get_all_projects_success(client: TestClient):
    """2. Verify authenticated user receives all projects owned by them."""
    headers = create_authenticated_user(client, "owner@example.com")

    # Create 2 projects
    client.post("/projects/", json={"name": "Alpha Service"}, headers=headers)
    client.post("/projects/", json={"name": "Beta Service"}, headers=headers)

    response = client.get("/projects/", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    names = [p["name"] for p in data]
    assert "Alpha Service" in names
    assert "Beta Service" in names


def test_get_project_by_id_success(client: TestClient):
    """3. Verify user can fetch project details by project ID."""
    headers = create_authenticated_user(client, "fetcher@example.com")
    create_res = client.post("/projects/", json={"name": "Target Project"}, headers=headers)
    project_id = create_res.json()["id"]

    response = client.get(f"/projects/{project_id}", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == project_id
    assert data["name"] == "Target Project"


def test_update_project_success(client: TestClient):
    """4. Verify project owner can update name, description, language, and status."""
    headers = create_authenticated_user(client, "updater@example.com")
    create_res = client.post("/projects/", json={
        "name": "Original Name",
        "description": "Original Description",
        "programming_language": "Python",
    }, headers=headers)
    project_id = create_res.json()["id"]
    original_updated_at = create_res.json()["updated_at"]

    update_payload = {
        "name": "Updated Name",
        "description": "Updated Description",
        "programming_language": "TypeScript",
        "status": "archived",
    }
    response = client.put(f"/projects/{project_id}", json=update_payload, headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == project_id
    assert data["name"] == "Updated Name"
    assert data["description"] == "Updated Description"
    assert data["programming_language"] == "TypeScript"
    assert data["status"] == "archived"


def test_delete_project_success(client: TestClient):
    """5. Verify project owner can successfully delete a project."""
    headers = create_authenticated_user(client, "deleter@example.com")
    create_res = client.post("/projects/", json={"name": "To Delete"}, headers=headers)
    project_id = create_res.json()["id"]

    delete_res = client.delete(f"/projects/{project_id}", headers=headers)
    assert delete_res.status_code == 200
    data = delete_res.json()
    assert data["message"] == "Project deleted successfully"
    assert data["id"] == project_id

    # Verify project is gone
    fetch_res = client.get(f"/projects/{project_id}", headers=headers)
    assert fetch_res.status_code == 404


def test_access_projects_without_authentication(client: TestClient):
    """6. Verify all endpoints reject requests lacking valid JWT with 401."""
    assert client.get("/projects/").status_code == 401
    assert client.post("/projects/", json={"name": "Proj"}).status_code == 401
    assert client.get("/projects/1").status_code == 401
    assert client.put("/projects/1", json={"name": "Proj"}).status_code == 401
    assert client.delete("/projects/1").status_code == 401


def test_try_accessing_another_users_project(client: TestClient):
    """7. Verify users cannot view, update, or delete projects belonging to other users."""
    user1_headers = create_authenticated_user(client, "user1@example.com")
    user2_headers = create_authenticated_user(client, "user2@example.com")

    # User 1 creates project
    res = client.post("/projects/", json={"name": "User 1 Secret Project"}, headers=user1_headers)
    user1_project_id = res.json()["id"]

    # User 2 tries to GET user 1's project -> 404 Not Found
    get_res = client.get(f"/projects/{user1_project_id}", headers=user2_headers)
    assert get_res.status_code == 404
    assert get_res.json()["detail"] == "Project not found"

    # User 2 lists projects -> should not see User 1's project
    list_res = client.get("/projects/", headers=user2_headers)
    assert list_res.status_code == 200
    assert len(list_res.json()) == 0

    # User 2 tries to PUT user 1's project -> 404 Not Found
    put_res = client.put(f"/projects/{user1_project_id}", json={"name": "Hijacked"}, headers=user2_headers)
    assert put_res.status_code == 404

    # User 2 tries to DELETE user 1's project -> 404 Not Found
    del_res = client.delete(f"/projects/{user1_project_id}", headers=user2_headers)
    assert del_res.status_code == 404

    # Confirm project still exists intact for User 1
    confirm_res = client.get(f"/projects/{user1_project_id}", headers=user1_headers)
    assert confirm_res.status_code == 200
    assert confirm_res.json()["name"] == "User 1 Secret Project"


def test_search_projects_by_name(client: TestClient):
    """8. Verify search query filters projects by name case-insensitively."""
    headers = create_authenticated_user(client, "searcher@example.com")

    client.post("/projects/", json={"name": "Frontend React App"}, headers=headers)
    client.post("/projects/", json={"name": "Backend FastAPI Service"}, headers=headers)
    client.post("/projects/", json={"name": "React Native Mobile"}, headers=headers)

    # Search for "react"
    res1 = client.get("/projects/?search=react", headers=headers)
    assert res1.status_code == 200
    data1 = res1.json()
    assert len(data1) == 2
    names1 = [p["name"] for p in data1]
    assert "Frontend React App" in names1
    assert "React Native Mobile" in names1

    # Search for "FASTAPI" (case-insensitive)
    res2 = client.get("/projects/?search=FASTAPI", headers=headers)
    assert res2.status_code == 200
    data2 = res2.json()
    assert len(data2) == 1
    assert data2[0]["name"] == "Backend FastAPI Service"

    # Search for non-existent substring
    res3 = client.get("/projects/?search=nonexistent", headers=headers)
    assert res3.status_code == 200
    assert res3.json() == []


def test_invalid_project_id(client: TestClient):
    """9. Verify non-existent project ID returns 404."""
    headers = create_authenticated_user(client, "invalid_id@example.com")
    response = client.get("/projects/999999", headers=headers)
    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found"
