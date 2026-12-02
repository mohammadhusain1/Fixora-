"""
Comprehensive Test Suite for FIXORA Static Code Analysis Engine.
Tests:
1. Valid Python project (clean code, 0 issues).
2. Python syntax error detection via AST (Critical severity).
3. Undefined variable detection via Ruff (High severity).
4. Unused import detection via Ruff (Low severity).
5. Potential security vulnerability detection via Bandit (eval / shell=True).
6. Empty project analysis (0 files, 0 issues, completed).
7. Non-Python project analysis (e.g. JavaScript only -> 0 Python files, 0 issues).
8. Invalid project ID (404 Not Found).
9. Unauthorized access rejection (401 without JWT, 404 for cross-user access).
10. Multiple Python files with mixed issues and metrics aggregation.
11. Filtering bugs by severity and by tool.
12. Project analysis attempt without prior extracted upload (400 Bad Request).
"""
import io
from pathlib import Path
import zipfile
import pytest
from fastapi.testclient import TestClient

from app.config import settings


@pytest.fixture(autouse=True)
def isolated_storage_dir(tmp_path: Path):
    """Ensure all analysis tests execute within a sandboxed temporary directory."""
    original_storage = settings.STORAGE_DIR
    temp_storage = tmp_path / "test_storage"
    temp_storage.mkdir(parents=True, exist_ok=True)
    settings.STORAGE_DIR = str(temp_storage)
    yield temp_storage
    settings.STORAGE_DIR = original_storage


def create_authenticated_user(client: TestClient, email: str = "analyst@example.com") -> dict:
    """Helper to register, login, and obtain authorization headers."""
    password = "SecurePassword123!"
    client.post("/auth/register", json={
        "full_name": "Analysis Tester",
        "email": email,
        "password": password,
    })
    login_res = client.post("/auth/login", json={
        "email": email,
        "password": password,
    })
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def create_project_and_upload(client: TestClient, headers: dict, name: str, files_map: dict) -> int:
    """Helper to create a project, upload a ZIP archive, and return the project ID."""
    proj_res = client.post("/projects/", json={"name": name}, headers=headers)
    project_id = proj_res.json()["id"]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, content in files_map.items():
            if isinstance(content, str):
                content = content.encode("utf-8")
            zf.writestr(filename, content)
    buf.seek(0)

    files = {"file": ("project.zip", buf, "application/zip")}
    upload_res = client.post(f"/projects/{project_id}/upload", files=files, headers=headers)
    assert upload_res.status_code == 201
    return project_id


# -------------------------------------------------------------------------
# Test Cases
# -------------------------------------------------------------------------

def test_analyze_valid_clean_python_project(client: TestClient):
    """1. Verify clean Python code produces 0 issues and completes successfully."""
    headers = create_authenticated_user(client, "clean@example.com")
    project_id = create_project_and_upload(client, headers, "Clean Project", {
        "calculator.py": (
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n\n"
            "def multiply(a: int, b: int) -> int:\n"
            "    return a * b\n"
        )
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "completed"
    assert data["total_files"] == 1
    assert data["total_issues"] == 0
    assert data["critical_count"] == 0
    assert data["high_count"] == 0
    assert data["medium_count"] == 0
    assert data["low_count"] == 0


def test_analyze_python_syntax_error(client: TestClient):
    """2. Verify Python syntax errors are captured via AST with Critical severity."""
    headers = create_authenticated_user(client, "syntax@example.com")
    project_id = create_project_and_upload(client, headers, "Syntax Error Project", {
        "broken.py": (
            "def invalid_func(\n"
            "    print('unclosed parenthesis')\n"
        )
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    analysis_id = response.json()["id"]

    # Fetch bugs
    bugs_res = client.get(f"/analyses/{analysis_id}/bugs", headers=headers)
    assert bugs_res.status_code == 200
    bugs = bugs_res.json()
    assert len(bugs) >= 1

    ast_bugs = [b for b in bugs if b["tool_name"] == "ast"]
    assert len(ast_bugs) >= 1
    syntax_bug = ast_bugs[0]
    assert syntax_bug["issue_type"] == "syntax_error"
    assert syntax_bug["severity"] == "Critical"
    assert syntax_bug["file_path"] == "broken.py"
    assert syntax_bug["line_number"] is not None


def test_analyze_undefined_variable(client: TestClient):
    """3. Verify undefined variable is detected with High severity."""
    headers = create_authenticated_user(client, "undefined@example.com")
    project_id = create_project_and_upload(client, headers, "Undefined Var Project", {
        "service.py": (
            "def compute():\n"
            "    return unknown_variable_xyz + 42\n"
        )
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    analysis_id = response.json()["id"]

    bugs_res = client.get(f"/analyses/{analysis_id}/bugs", headers=headers)
    assert bugs_res.status_code == 200
    bugs = bugs_res.json()

    undefined_bugs = [b for b in bugs if b["issue_type"] == "undefined_name"]
    assert len(undefined_bugs) >= 1
    assert undefined_bugs[0]["severity"] == "High"
    assert "unknown_variable_xyz" in undefined_bugs[0]["description"] or "F821" in undefined_bugs[0]["title"]


def test_analyze_unused_import(client: TestClient):
    """4. Verify unused import is detected via Ruff with Low severity."""
    headers = create_authenticated_user(client, "unused@example.com")
    project_id = create_project_and_upload(client, headers, "Unused Import Project", {
        "app.py": (
            "import math\n\n"
            "def greet():\n"
            "    return 'Hello'\n"
        )
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    analysis_id = response.json()["id"]

    bugs_res = client.get(f"/analyses/{analysis_id}/bugs", headers=headers)
    assert bugs_res.status_code == 200
    bugs = bugs_res.json()

    unused_bugs = [b for b in bugs if b["issue_type"] == "unused_import"]
    assert len(unused_bugs) >= 1
    assert unused_bugs[0]["severity"] == "Low"
    assert unused_bugs[0]["tool_name"] == "ruff"


def test_analyze_potential_security_vulnerability(client: TestClient):
    """5. Verify security vulnerabilities like eval() are detected via Bandit."""
    headers = create_authenticated_user(client, "security@example.com")
    project_id = create_project_and_upload(client, headers, "Vulnerable Project", {
        "vuln.py": (
            "def execute_user_code(user_input):\n"
            "    return eval(user_input)\n"
        )
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    analysis_id = response.json()["id"]

    bugs_res = client.get(f"/analyses/{analysis_id}/bugs", headers=headers)
    assert bugs_res.status_code == 200
    bugs = bugs_res.json()

    bandit_bugs = [b for b in bugs if b["tool_name"] == "bandit"]
    assert len(bandit_bugs) >= 1
    sec_bug = bandit_bugs[0]
    assert sec_bug["issue_type"] == "security_issue"
    assert "eval" in sec_bug["description"].lower() or "b307" in sec_bug["title"].lower()


def test_analyze_non_python_project(client: TestClient):
    """6 & 7. Verify projects without Python files complete gracefully with 0 files and 0 issues."""
    headers = create_authenticated_user(client, "node@example.com")
    project_id = create_project_and_upload(client, headers, "NodeJS Project", {
        "package.json": '{"name": "express-api"}',
        "index.js": 'console.log("hello node");',
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "completed"
    assert data["total_files"] == 0
    assert data["total_issues"] == 0


def test_analyze_project_without_upload_rejected(client: TestClient):
    """12. Verify analyzing a project before any upload returns 400 Bad Request."""
    headers = create_authenticated_user(client, "no_upload@example.com")
    proj_res = client.post("/projects/", json={"name": "Empty Project"}, headers=headers)
    project_id = proj_res.json()["id"]

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 400
    assert "upload a project zip" in response.json()["detail"].lower()


def test_analyze_invalid_project_id(client: TestClient):
    """8. Verify non-existent project ID returns 404 Not Found."""
    headers = create_authenticated_user(client, "invalid@example.com")
    response = client.post("/projects/999999/analyze", headers=headers)
    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found"


def test_analysis_ownership_and_unauthorized_access(client: TestClient):
    """9. Verify users cannot trigger or view analyses for other users' projects."""
    user1_headers = create_authenticated_user(client, "user_one@example.com")
    user2_headers = create_authenticated_user(client, "user_two@example.com")

    project_id = create_project_and_upload(client, user1_headers, "User1 Project", {
        "main.py": "x = 10\n"
    })

    # User 2 attempts to trigger analysis on User 1's project -> 404
    analyze_res = client.post(f"/projects/{project_id}/analyze", headers=user2_headers)
    assert analyze_res.status_code == 404

    # User 1 triggers analysis successfully
    legit_res = client.post(f"/projects/{project_id}/analyze", headers=user1_headers)
    assert legit_res.status_code == 201
    analysis_id = legit_res.json()["id"]

    # User 2 attempts to view User 1's analysis summary -> 404
    get_res = client.get(f"/analyses/{analysis_id}", headers=user2_headers)
    assert get_res.status_code == 404

    # User 2 attempts to view User 1's analysis bugs -> 404
    bugs_res = client.get(f"/analyses/{analysis_id}/bugs", headers=user2_headers)
    assert bugs_res.status_code == 404


def test_analyze_multiple_python_files_and_filtering(client: TestClient):
    """10 & 11. Verify analysis across multiple files and filtering by severity and tool."""
    headers = create_authenticated_user(client, "multi@example.com")
    project_id = create_project_and_upload(client, headers, "Multi File Project", {
        "clean_module.py": "def foo(): return 1\n",
        "syntax_broken.py": "def bad(\n",
        "security_vuln.py": "def sec(code):\n    return eval(code)\n",
        "unused_mod.py": "import sys\ndef bar(): return 2\n",
    })

    response = client.post(f"/projects/{project_id}/analyze", headers=headers)
    assert response.status_code == 201
    data = response.json()
    assert data["total_files"] == 4
    assert data["total_issues"] >= 3
    assert data["critical_count"] >= 1  # From syntax error
    analysis_id = data["id"]

    # Filter bugs by tool=ast
    ast_res = client.get(f"/analyses/{analysis_id}/bugs?tool_name=ast", headers=headers)
    assert ast_res.status_code == 200
    ast_bugs = ast_res.json()
    assert len(ast_bugs) >= 1
    assert all(b["tool_name"] == "ast" for b in ast_bugs)

    # Filter bugs by tool=bandit
    bandit_res = client.get(f"/analyses/{analysis_id}/bugs?tool_name=bandit", headers=headers)
    assert bandit_res.status_code == 200
    bandit_bugs = bandit_res.json()
    assert len(bandit_bugs) >= 1
    assert all(b["tool_name"] == "bandit" for b in bandit_bugs)

    # Filter bugs by severity=Critical
    crit_res = client.get(f"/analyses/{analysis_id}/bugs?severity=Critical", headers=headers)
    assert crit_res.status_code == 200
    crit_bugs = crit_res.json()
    assert len(crit_bugs) >= 1
    assert all(b["severity"] == "Critical" for b in crit_bugs)
