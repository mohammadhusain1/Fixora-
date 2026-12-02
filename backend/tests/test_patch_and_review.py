"""
Unit and Integration Tests for Step 7:
Fix Review, Approval, Rejection, Safe Application, and Change History.
"""
from datetime import datetime
import io
import os
from pathlib import Path
from typing import Any, Dict, Optional
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.database.models import AIFixSuggestion, Analysis, AppliedFix, Bug, Project, Upload
from app.services.ai.base_provider import BaseAIProvider
from app.services.patch_service import PatchService
from tests.conftest import TestingSessionLocal


class MockAIProvider(BaseAIProvider):
    """Mock AI Provider for deterministic review tests."""

    def __init__(self, response_data: Optional[Dict[str, Any]] = None):
        self.response_data = response_data or {
            "explanation": "Variable `unknown_var` is referenced without definition.",
            "root_cause": "Missing initialization before use in calculation.",
            "impact": "Causes runtime NameError.",
            "suggested_fix": "Replace `unknown_var` with a constant 10.",
            "corrected_code": "x = 10 + 1",
            "reasoning": "Provides defined integer value.",
            "confidence": "high",
        }
        self.call_count = 0

    @property
    def model_identifier(self) -> str:
        return "mock/patch-test-model"

    async def generate_structured_fix(
        self,
        prompt: str,
        system_instruction: str,
    ) -> Dict[str, Any]:
        self.call_count += 1
        return self.response_data


@pytest.fixture(autouse=True)
def isolated_storage_dir(tmp_path: Path):
    """Ensure test runs in isolated temporary storage."""
    original_storage = settings.STORAGE_DIR
    temp_storage = tmp_path / "test_patch_storage"
    temp_storage.mkdir(parents=True, exist_ok=True)
    settings.STORAGE_DIR = str(temp_storage)
    yield temp_storage
    settings.STORAGE_DIR = original_storage


def create_authenticated_user(client: TestClient, email: str = "patch_user@example.com") -> dict:
    """Helper to create and authenticate a user."""
    password = "SecurePassword123!"
    client.post("/auth/register", json={
        "full_name": "Patch User",
        "email": email,
        "password": password,
    })
    login_res = client.post("/auth/login", json={
        "email": email,
        "password": password,
    })
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def setup_project_with_suggestion(
    client: TestClient,
    headers: dict,
    monkeypatch,
    filename: str = "buggy.py",
    code_content: str = "x = unknown_var + 1\n",
    corrected_code: str = "x = 10 + 1",
) -> Dict[str, Any]:
    """Helper to set up a project, upload, analysis, and generate an AI fix suggestion."""
    mock_provider = MockAIProvider(response_data={
        "explanation": "Undefined variable `unknown_var`.",
        "root_cause": "Missing variable declaration.",
        "impact": "Runtime NameError.",
        "suggested_fix": "Initialize variable.",
        "corrected_code": corrected_code,
        "reasoning": "Safe replacement.",
        "confidence": "high",
    })
    monkeypatch.setattr("app.services.ai.ai_service.get_ai_provider", lambda: mock_provider)
    monkeypatch.setattr("app.services.ai.factory.get_ai_provider", lambda: mock_provider)
    monkeypatch.setattr(settings, "AI_API_KEY", "mock-valid-key")

    proj_res = client.post("/projects/", json={"name": "Patch Test Project"}, headers=headers)
    project_id = proj_res.json()["id"]

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(filename, code_content.encode("utf-8"))
    buf.seek(0)

    files = {"file": ("project.zip", buf, "application/zip")}
    client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    analyze_res = client.post(f"/projects/{project_id}/analyze", headers=headers)
    analysis_id = analyze_res.json()["id"]

    review_res = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    suggestions = review_res.json()["suggestions"]
    assert len(suggestions) >= 1
    suggestion_id = suggestions[0]["id"]

    return {
        "project_id": project_id,
        "analysis_id": analysis_id,
        "suggestion_id": suggestion_id,
        "filename": filename,
        "code_content": code_content,
        "corrected_code": corrected_code,
    }


def test_approve_pending_suggestion(client: TestClient, monkeypatch):
    """1. Verify an authenticated user can approve a pending AI fix suggestion."""
    headers = create_authenticated_user(client, "approve_user@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    # Verify initial status is pending_review
    detail_res = client.get(f"/ai-suggestions/{s_id}", headers=headers)
    assert detail_res.status_code == 200
    assert detail_res.json()["status"] == "pending_review"

    # Approve suggestion
    approve_res = client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)
    assert approve_res.status_code == 200
    res_data = approve_res.json()
    assert res_data["message"] == "AI fix suggestion approved successfully"
    assert res_data["suggestion"]["status"] == "approved"
    assert res_data["suggestion"]["reviewed_by"] is not None
    assert res_data["suggestion"]["reviewed_at"] is not None

    # Approval must NOT apply the fix automatically
    assert res_data["suggestion"]["applied_at"] is None
    db = TestingSessionLocal()
    applied_count = db.query(AppliedFix).filter(AppliedFix.suggestion_id == s_id).count()
    assert applied_count == 0
    db.close()


def test_reject_pending_suggestion(client: TestClient, monkeypatch):
    """2. Verify an authenticated user can reject a pending suggestion with optional reason."""
    headers = create_authenticated_user(client, "reject_user@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    reason = "False positive; this variable is injected dynamically by the framework."
    reject_res = client.post(
        f"/ai-suggestions/{s_id}/reject",
        json={"reason": reason},
        headers=headers,
    )
    assert reject_res.status_code == 200
    res_data = reject_res.json()
    assert res_data["message"] == "AI fix suggestion rejected successfully"
    assert res_data["suggestion"]["status"] == "rejected"
    assert res_data["suggestion"]["rejection_reason"] == reason
    assert res_data["suggestion"]["reviewed_by"] is not None
    assert res_data["suggestion"]["reviewed_at"] is not None


def test_cannot_approve_already_rejected(client: TestClient, monkeypatch):
    """3. Verify a rejected suggestion cannot subsequently be approved."""
    headers = create_authenticated_user(client, "no_approve_rejected@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    client.post(f"/ai-suggestions/{s_id}/reject", headers=headers)

    # Attempt to approve rejected suggestion
    res = client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)
    assert res.status_code == 400
    assert "rejected" in res.json()["detail"].lower()


def test_cannot_reject_already_approved(client: TestClient, monkeypatch):
    """4. Verify an approved suggestion cannot subsequently be rejected."""
    headers = create_authenticated_user(client, "no_reject_approved@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)

    # Attempt to reject approved suggestion
    res = client.post(f"/ai-suggestions/{s_id}/reject", headers=headers)
    assert res.status_code == 400
    assert "approved" in res.json()["detail"].lower()


def test_cannot_apply_pending_suggestion(client: TestClient, monkeypatch):
    """5. Verify pending suggestions cannot be applied without prior approval."""
    headers = create_authenticated_user(client, "no_apply_pending@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 400
    assert "approved" in apply_res.json()["detail"].lower()


def test_cannot_apply_rejected_suggestion(client: TestClient, monkeypatch):
    """6. Verify rejected suggestions can never be applied."""
    headers = create_authenticated_user(client, "no_apply_rejected@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    client.post(f"/ai-suggestions/{s_id}/reject", headers=headers)

    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 400
    assert "rejected" in apply_res.json()["detail"].lower()


def test_apply_approved_suggestion_success(client: TestClient, monkeypatch):
    """7. Verify successfully applying an approved fix to the isolated workspace."""
    headers = create_authenticated_user(client, "apply_success@example.com")
    data = setup_project_with_suggestion(
        client,
        headers,
        monkeypatch,
        filename="main.py",
        code_content="x = unknown_var + 1\n",
        corrected_code="x = 10 + 1",
    )
    s_id = data["suggestion_id"]
    p_id = data["project_id"]

    # Approve
    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)

    # Apply
    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 200
    result = apply_res.json()
    assert result["status"] == "applied"
    assert result["target_file"] == "main.py"
    assert result["original_content_hash"] is not None
    assert result["patched_content_hash"] is not None
    assert result["original_content_hash"] != result["patched_content_hash"]

    # Verify suggestion state updated in database
    detail_res = client.get(f"/ai-suggestions/{s_id}", headers=headers)
    assert detail_res.json()["status"] == "applied"
    assert detail_res.json()["applied_at"] is not None

    # Verify workspace file contains the patched code
    db = TestingSessionLocal()
    upload = db.query(Upload).filter(Upload.project_id == p_id).first()
    workspace_dir = PatchService.get_workspace_dir(p_id, upload.id)
    workspace_file = workspace_dir / "main.py"
    assert workspace_file.exists()
    assert workspace_file.read_text(encoding="utf-8") == "x = 10 + 1\n"

    # CRITICAL: Verify original extracted source file remains UNCHANGED!
    extracted_file = Path(upload.extracted_path) / "main.py"
    assert extracted_file.exists()
    assert extracted_file.read_text(encoding="utf-8") == "x = unknown_var + 1\n"
    db.close()


def test_cannot_apply_suggestion_twice(client: TestClient, monkeypatch):
    """8. Verify an applied fix cannot be re-applied accidentally."""
    headers = create_authenticated_user(client, "no_apply_twice@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)
    first_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert first_res.status_code == 200

    # Second application must fail
    second_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert second_res.status_code == 400
    assert "already been applied" in second_res.json()["detail"].lower()


def test_target_file_missing(client: TestClient, monkeypatch):
    """9. Verify 404 is returned if the target file does not exist in the workspace."""
    headers = create_authenticated_user(client, "missing_file@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]
    p_id = data["project_id"]

    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)

    # Delete target file from extracted directory before applying
    db = TestingSessionLocal()
    upload = db.query(Upload).filter(Upload.project_id == p_id).first()
    target = Path(upload.extracted_path) / data["filename"]
    if target.exists():
        target.unlink()
    db.close()

    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 404
    assert "does not exist" in apply_res.json()["detail"].lower()

    # Verify suggestion status transitioned to apply_failed
    detail_res = client.get(f"/ai-suggestions/{s_id}", headers=headers)
    assert detail_res.json()["status"] == "apply_failed"


def test_target_file_changed_after_analysis(client: TestClient, monkeypatch):
    """10. Verify 409 Conflict is returned when target file content was modified after analysis."""
    headers = create_authenticated_user(client, "conflict_user@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch, code_content="x = unknown_var + 1\n")
    s_id = data["suggestion_id"]
    p_id = data["project_id"]

    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)

    # Mutate the source file in the extracted directory to simulate out-of-band edit
    db = TestingSessionLocal()
    upload = db.query(Upload).filter(Upload.project_id == p_id).first()
    target = Path(upload.extracted_path) / data["filename"]
    target.write_text("x = completely_different_variable + 99\n", encoding="utf-8")
    db.close()

    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 409
    assert "changed since analysis" in apply_res.json()["detail"].lower()

    # Verify status changed to apply_failed
    detail_res = client.get(f"/ai-suggestions/{s_id}", headers=headers)
    assert detail_res.json()["status"] == "apply_failed"


def test_ambiguous_patch_context(client: TestClient, monkeypatch):
    """11. Verify 409 Conflict is returned when the snippet matches multiple locations without unique line context."""
    headers = create_authenticated_user(client, "ambiguous_user@example.com")
    # File with duplicate snippet and non-matching line number
    data = setup_project_with_suggestion(
        client,
        headers,
        monkeypatch,
        code_content="x = unknown_var + 1\ny = 2\nx = unknown_var + 1\n",
    )
    s_id = data["suggestion_id"]

    # Set line_number to None in DB to induce ambiguity
    db = TestingSessionLocal()
    sugg = db.query(AIFixSuggestion).filter(AIFixSuggestion.id == s_id).first()
    sugg.bug.line_number = None
    db.commit()
    db.close()

    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)

    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 409
    assert "ambiguous" in apply_res.json()["detail"].lower()


def test_path_traversal_attempt(client: TestClient, monkeypatch):
    """12. Verify directory traversal attempts in bug.file_path are strictly rejected."""
    headers = create_authenticated_user(client, "traversal_user@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]

    # Alter bug file_path in DB to attempt traversal
    db = TestingSessionLocal()
    sugg = db.query(AIFixSuggestion).filter(AIFixSuggestion.id == s_id).first()
    sugg.bug.file_path = "../../etc/passwd"
    db.commit()
    db.close()

    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)

    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 400
    assert "traversal" in apply_res.json()["detail"].lower() or "outside" in apply_res.json()["detail"].lower()


def test_symlink_escape_attempt(client: TestClient, monkeypatch, tmp_path: Path):
    """13. Verify symlink targets are forbidden and rejected."""
    headers = create_authenticated_user(client, "symlink_user@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]
    p_id = data["project_id"]

    db = TestingSessionLocal()
    upload = db.query(Upload).filter(Upload.project_id == p_id).first()
    extracted_dir = Path(upload.extracted_path)

    # Attempt to create symlink (if OS allows without privilege)
    external_target = tmp_path / "external_secret.py"
    external_target.write_text("SECRET = 'test'\n", encoding="utf-8")
    symlink_file = extracted_dir / "symlink_link.py"

    try:
        os.symlink(external_target, symlink_file)
        has_symlink = True
    except (OSError, NotImplementedError):
        has_symlink = False

    if has_symlink:
        sugg = db.query(AIFixSuggestion).filter(AIFixSuggestion.id == s_id).first()
        sugg.bug.file_path = "symlink_link.py"
        sugg.bug.code_snippet = "SECRET = 'test'"
        sugg.corrected_code = "SECRET = 'redacted'"
        db.commit()
        db.close()

        client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)
        apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
        assert apply_res.status_code == 400
        assert "symlink" in apply_res.json()["detail"].lower()
    else:
        db.close()
        # On Windows without developer mode, symlink creation requires admin; test security method directly
        with pytest.raises(Exception) as exc_info:
            from app.services.patch_service import PatchSecurityError, PatchService
            mock_workspace = tmp_path / "mock_workspace"
            mock_workspace.mkdir(parents=True, exist_ok=True)
            PatchService.validate_safe_path(mock_workspace, "../../outside.py")
        assert "traversal" in str(exc_info.value).lower()


def test_user_cannot_access_or_modify_another_users_suggestion(client: TestClient, monkeypatch):
    """14. Verify authorization boundaries: users cannot view, approve, reject, or apply other users' suggestions."""
    user1_headers = create_authenticated_user(client, "owner_user@example.com")
    user2_headers = create_authenticated_user(client, "stranger_user@example.com")

    data = setup_project_with_suggestion(client, user1_headers, monkeypatch)
    s_id = data["suggestion_id"]
    p_id = data["project_id"]

    # User 2 tries GET suggestion
    assert client.get(f"/ai-suggestions/{s_id}", headers=user2_headers).status_code == 404

    # User 2 tries approve
    assert client.post(f"/ai-suggestions/{s_id}/approve", headers=user2_headers).status_code == 404

    # User 2 tries reject
    assert client.post(f"/ai-suggestions/{s_id}/reject", headers=user2_headers).status_code == 404

    # User 2 tries apply
    assert client.post(f"/ai-suggestions/{s_id}/apply", headers=user2_headers).status_code == 404

    # User 2 tries get applied fixes
    assert client.get(f"/projects/{p_id}/applied-fixes", headers=user2_headers).status_code == 404


def test_applied_fix_history_recorded_and_retrieved(client: TestClient, monkeypatch):
    """15. Verify audit history records are persisted and accessible via GET /projects/{id}/applied-fixes."""
    headers = create_authenticated_user(client, "history_user@example.com")
    data = setup_project_with_suggestion(client, headers, monkeypatch)
    s_id = data["suggestion_id"]
    p_id = data["project_id"]

    # Initial history is empty
    empty_res = client.get(f"/projects/{p_id}/applied-fixes", headers=headers)
    assert empty_res.status_code == 200
    assert empty_res.json() == []

    # Approve and apply fix
    client.post(f"/ai-suggestions/{s_id}/approve", headers=headers)
    apply_res = client.post(f"/ai-suggestions/{s_id}/apply", headers=headers)
    assert apply_res.status_code == 200

    # Retrieve history
    history_res = client.get(f"/projects/{p_id}/applied-fixes", headers=headers)
    assert history_res.status_code == 200
    records = history_res.json()
    assert len(records) == 1
    rec = records[0]
    assert rec["project_id"] == p_id
    assert rec["suggestion_id"] == s_id
    assert rec["target_file"] == data["filename"]
    assert rec["status"] == "applied"
    assert rec["original_content_hash"] is not None
    assert rec["patched_content_hash"] is not None
    assert rec["applied_at"] is not None
    # Verify no absolute paths are exposed
    assert not rec["target_file"].startswith("/")
    assert not (len(rec["target_file"]) > 1 and rec["target_file"][1] == ":")
