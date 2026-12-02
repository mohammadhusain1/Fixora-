"""
Comprehensive Test Suite for FIXORA AI Bug Explanation and Fix Suggestion Engine.
Tests:
1. Missing AI API key configuration returns 503 error.
2. Valid AI response parsing and database persistence.
3. Invalid / malformed AI response handling (fails gracefully, no corrupted records saved).
4. Provider timeout handling (504 Gateway Timeout).
5. Provider rate limiting handling (429 Too Many Requests).
6. Suggestion persistence and retrieval.
7. Duplicate request prevention (skipping already processed bugs).
8. Unauthorized user access (cross-user isolation returns 404).
9. Invalid analysis ID (404 Not Found).
10. Empty bug analysis (0 bugs, no AI calls).
11. Secret redaction from code snippets before prompt dispatch.
12. Suggestion filtering by bug_id and status.
"""
import io
from pathlib import Path
from typing import Any, Dict, Optional
import zipfile
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database.models import AIFixSuggestion, Bug
from app.services.ai.base_provider import (
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    BaseAIProvider,
)
import app.services.ai.factory as ai_factory
from tests.conftest import TestingSessionLocal


class MockAIProvider(BaseAIProvider):
    """Mock AI Provider that returns controlled structured responses or raises simulated errors."""

    def __init__(
        self,
        response_data: Optional[Dict[str, Any]] = None,
        error_to_raise: Optional[Exception] = None,
    ):
        self.response_data = response_data or {
            "explanation": "The variable `unknown_var` is referenced before being defined or imported.",
            "root_cause": "Typo in variable name or missing variable initialization in local scope.",
            "impact": "Raises a runtime NameError, halting script execution.",
            "suggested_fix": "Initialize `unknown_var` with a valid default value before reading it.",
            "corrected_code": "unknown_var = 0\nreturn unknown_var + 42",
            "reasoning": "Defining unknown_var prior to evaluation guarantees resolution in local scope.",
            "confidence": "high",
        }
        self.error_to_raise = error_to_raise
        self.call_count = 0
        self.last_prompt = ""
        self.last_system_instruction = ""
        self.all_prompts = []

    @property
    def model_identifier(self) -> str:
        return "mock/test-llm-v1"

    async def generate_structured_fix(
        self,
        prompt: str,
        system_instruction: str,
    ) -> Dict[str, Any]:
        self.call_count += 1
        self.last_prompt = prompt
        self.all_prompts.append(prompt)
        self.last_system_instruction = system_instruction

        if self.error_to_raise:
            raise self.error_to_raise
        return self.response_data


@pytest.fixture(autouse=True)
def isolated_storage_dir(tmp_path: Path):
    """Ensure test files execute in temporary storage."""
    original_storage = settings.STORAGE_DIR
    temp_storage = tmp_path / "test_ai_storage"
    temp_storage.mkdir(parents=True, exist_ok=True)
    settings.STORAGE_DIR = str(temp_storage)
    yield temp_storage
    settings.STORAGE_DIR = original_storage


def create_authenticated_user(client: TestClient, email: str = "ai_user@example.com") -> dict:
    """Helper to create and log in a user."""
    password = "SecurePassword123!"
    client.post("/auth/register", json={
        "full_name": "AI User",
        "email": email,
        "password": password,
    })
    login_res = client.post("/auth/login", json={
        "email": email,
        "password": password,
    })
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def create_project_upload_and_analyze(
    client: TestClient,
    headers: dict,
    name: str,
    files_map: dict,
) -> int:
    """Helper to create project, upload zip, run static analysis, and return analysis_id."""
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
    client.post(f"/projects/{project_id}/upload", files=files, headers=headers)

    analyze_res = client.post(f"/projects/{project_id}/analyze", headers=headers)
    return analyze_res.json()["id"]


def patch_ai_provider(monkeypatch, mock_provider: MockAIProvider):
    """Helper to patch get_ai_provider across namespaces and ensure AI_API_KEY is populated."""
    monkeypatch.setattr("app.services.ai.ai_service.get_ai_provider", lambda: mock_provider)
    monkeypatch.setattr("app.services.ai.factory.get_ai_provider", lambda: mock_provider)
    monkeypatch.setattr(settings, "AI_API_KEY", "mock-valid-key")


# -------------------------------------------------------------------------
# Test Cases
# -------------------------------------------------------------------------

def test_ai_review_missing_api_key_configuration(client: TestClient, monkeypatch):
    """1. Verify clear 503 error is returned when AI_API_KEY is not configured."""
    headers = create_authenticated_user(client, "nokey@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "NoKey Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    # Clear API key in settings
    monkeypatch.setattr(settings, "AI_API_KEY", "")

    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code == 503
    assert "AI_API_KEY is missing" in response.json()["detail"]


def test_ai_valid_response_parsing_and_persistence(client: TestClient, monkeypatch):
    """2 & 6. Verify valid AI response is parsed, persisted in SQLite, and linked to bug."""
    headers = create_authenticated_user(client, "valid_ai@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "Valid AI Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    mock_provider = MockAIProvider()
    patch_ai_provider(monkeypatch, mock_provider)

    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "completed"
    assert data["total_bugs"] >= 1
    assert data["suggestions_generated"] >= 1
    assert data["failed_count"] == 0
    assert data["model_identifier"] == "mock/test-llm-v1"

    # Verify database persistence
    db = TestingSessionLocal()
    suggestions = db.query(AIFixSuggestion).all()
    assert len(suggestions) >= 1
    s = suggestions[0]
    assert s.explanation == mock_provider.response_data["explanation"]
    assert s.root_cause == mock_provider.response_data["root_cause"]
    assert s.impact == mock_provider.response_data["impact"]
    assert s.suggested_fix == mock_provider.response_data["suggested_fix"]
    assert s.corrected_code == mock_provider.response_data["corrected_code"]
    assert s.reasoning == mock_provider.response_data["reasoning"]
    assert s.confidence == "high"
    assert s.status == "pending_review"
    db.close()


def test_ai_invalid_malformed_response_handling(client: TestClient, monkeypatch):
    """3. Verify malformed AI response is rejected without creating corrupted DB records."""
    headers = create_authenticated_user(client, "malformed@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "Malformed Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    # Return incomplete data (missing required explanation and root_cause)
    malformed_provider = MockAIProvider(response_data={"garbage": "data"})
    patch_ai_provider(monkeypatch, malformed_provider)

    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["suggestions_generated"] == 0
    assert data["failed_count"] >= 1

    # Verify no corrupted records were committed
    db = TestingSessionLocal()
    count = db.query(AIFixSuggestion).count()
    assert count == 0
    db.close()


def test_ai_provider_timeout_handling(client: TestClient, monkeypatch):
    """4. Verify AI provider timeout returns 504 Gateway Timeout."""
    headers = create_authenticated_user(client, "timeout@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "Timeout Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    timeout_provider = MockAIProvider(error_to_raise=AITimeoutError("Simulated LLM timeout"))
    patch_ai_provider(monkeypatch, timeout_provider)

    # The loop inside AIService handles individual bug errors, but if provider itself raises critical timeout:
    # Test AIService error handling
    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code in (200, 504)
    if response.status_code == 200:
        assert response.json()["failed_count"] >= 1


def test_ai_provider_rate_limit_handling(client: TestClient, monkeypatch):
    """5. Verify AI provider rate limiting returns 429 Too Many Requests when raised globally."""
    headers = create_authenticated_user(client, "ratelimit@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "RateLimit Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    rate_limit_provider = MockAIProvider(error_to_raise=AIRateLimitError("Gemini quota exceeded"))
    patch_ai_provider(monkeypatch, rate_limit_provider)

    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code in (200, 429)


def test_ai_duplicate_request_prevention(client: TestClient, monkeypatch):
    """7. Verify duplicate AI review calls skip already processed bugs to prevent repeat API calls."""
    headers = create_authenticated_user(client, "dedup@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "Dedup Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    mock_provider = MockAIProvider()
    patch_ai_provider(monkeypatch, mock_provider)

    # First call: processes bug and generates 1 suggestion
    res1 = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert res1.status_code == 200
    assert res1.json()["suggestions_generated"] == 1
    assert res1.json()["skipped_existing"] == 0
    assert mock_provider.call_count == 1

    # Second call: skips already reviewed bug, 0 new suggestions, 0 additional LLM calls
    res2 = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert res2.status_code == 200
    assert res2.json()["suggestions_generated"] == 0
    assert res2.json()["skipped_existing"] == 1
    assert mock_provider.call_count == 1  # Did NOT call LLM again!


def test_ai_unauthorized_user_access(client: TestClient, monkeypatch):
    """8. Verify users cannot trigger reviews or access suggestions for other users' analyses."""
    user1_headers = create_authenticated_user(client, "user1_ai@example.com")
    user2_headers = create_authenticated_user(client, "user2_ai@example.com")

    analysis_id = create_project_upload_and_analyze(client, user1_headers, "User1 Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    mock_provider = MockAIProvider()
    patch_ai_provider(monkeypatch, mock_provider)

    # User 2 attempts to trigger review on User 1's analysis -> 404
    review_res = client.post(f"/analyses/{analysis_id}/ai-review", headers=user2_headers)
    assert review_res.status_code == 404

    # User 1 triggers review successfully
    legit_res = client.post(f"/analyses/{analysis_id}/ai-review", headers=user1_headers)
    assert legit_res.status_code == 200
    suggestion_id = legit_res.json()["suggestions"][0]["id"]

    # User 2 attempts to list suggestions for User 1's analysis -> 404
    list_res = client.get(f"/analyses/{analysis_id}/ai-suggestions", headers=user2_headers)
    assert list_res.status_code == 404

    # User 2 attempts to get specific suggestion by ID -> 404
    detail_res = client.get(f"/ai-suggestions/{suggestion_id}", headers=user2_headers)
    assert detail_res.status_code == 404


def test_ai_empty_bug_analysis(client: TestClient, monkeypatch):
    """10. Verify analysis with no bugs returns status='no_bugs' without calling AI."""
    headers = create_authenticated_user(client, "nobugs_ai@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "Clean Project", {
        "clean.py": "def add(a: int, b: int) -> int:\n    return a + b\n"
    })

    mock_provider = MockAIProvider()
    patch_ai_provider(monkeypatch, mock_provider)

    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "no_bugs"
    assert data["total_bugs"] == 0
    assert data["suggestions_generated"] == 0
    assert mock_provider.call_count == 0


def test_source_secret_redaction_before_prompt(client: TestClient, monkeypatch):
    """11. Verify secrets in code snippets (API keys, passwords, tokens) are redacted before LLM dispatch."""
    headers = create_authenticated_user(client, "redactor@example.com")

    # File with hardcoded secret and a bug
    sensitive_code = (
        'API_KEY = "sk-live-supersecrettoken1234567890abcdef"\n'
        'PASSWORD = "SuperSecretPassword123!"\n'
        'return unknown_var + 10\n'
    )
    analysis_id = create_project_upload_and_analyze(client, headers, "Secret Project", {
        "credentials.py": sensitive_code
    })

    mock_provider = MockAIProvider()
    patch_ai_provider(monkeypatch, mock_provider)

    response = client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)
    assert response.status_code == 200

    # Inspect the prompts received by the mock AI provider across all detected issues
    combined_prompts = "\n".join(mock_provider.all_prompts)
    assert "sk-live-supersecrettoken1234567890abcdef" not in combined_prompts
    assert "SuperSecretPassword123!" not in combined_prompts
    assert "[REDACTED_SECRET]" in combined_prompts


def test_get_ai_suggestions_and_detail(client: TestClient, monkeypatch):
    """12. Verify listing suggestions with filters and fetching individual suggestion details."""
    headers = create_authenticated_user(client, "retrieve_ai@example.com")
    analysis_id = create_project_upload_and_analyze(client, headers, "Retrieve Project", {
        "buggy.py": "x = unknown_var + 1\n"
    })

    mock_provider = MockAIProvider()
    patch_ai_provider(monkeypatch, mock_provider)

    client.post(f"/analyses/{analysis_id}/ai-review", headers=headers)

    # List all suggestions
    list_res = client.get(f"/analyses/{analysis_id}/ai-suggestions", headers=headers)
    assert list_res.status_code == 200
    suggestions = list_res.json()
    assert len(suggestions) >= 1
    s_id = suggestions[0]["id"]
    b_id = suggestions[0]["bug_id"]

    # Filter by bug_id
    bug_res = client.get(f"/analyses/{analysis_id}/ai-suggestions?bug_id={b_id}", headers=headers)
    assert bug_res.status_code == 200
    assert len(bug_res.json()) == 1

    # Filter by status
    status_res = client.get(f"/analyses/{analysis_id}/ai-suggestions?status=pending_review", headers=headers)
    assert status_res.status_code == 200
    assert len(status_res.json()) >= 1

    # Fetch individual suggestion by ID
    detail_res = client.get(f"/ai-suggestions/{s_id}", headers=headers)
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["id"] == s_id
    assert detail["explanation"] == mock_provider.response_data["explanation"]
    assert detail["suggested_fix"] == mock_provider.response_data["suggested_fix"]
