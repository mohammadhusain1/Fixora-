"""
Unit and Integration Tests for Step 8:
Docker Sandbox Testing Engine, Test Detection, Comparison, and Fix Verification.
"""
from datetime import datetime
import io
from pathlib import Path
from typing import Any, Dict, List, Optional
import zipfile

from fastapi.testclient import TestClient
import pytest

from app.config import settings
from app.database.models import AIFixSuggestion, AppliedFix, Project, TestExecution, Upload
from app.services.docker.comparison_service import ComparisonService
from app.services.docker.docker_sandbox_service import (
    DockerSandboxError,
    DockerSandboxService,
    DockerUnavailableError,
    ExecutionResult,
)
from app.services.docker.test_detection_service import TestDetectionService, TestPlan
from app.services.patch_service import PatchService
from tests.conftest import TestingSessionLocal


class MockDockerExecResult:
    """Mock execution result returned by container.exec_run."""
    def __init__(self, exit_code: int = 0, stdout: bytes = b"", stderr: bytes = b""):
        self.exit_code = exit_code
        self.output = (stdout, stderr)


class MockContainer:
    """Mock Docker container tracking security parameters and cleanup operations."""
    def __init__(self, create_kwargs: dict, exec_result: Optional[MockDockerExecResult] = None):
        self.id = "mock-container-abc12345"
        self.create_kwargs = create_kwargs
        self.exec_result = exec_result or MockDockerExecResult(
            exit_code=0,
            stdout=b"====== 3 passed in 0.05s ======",
            stderr=b"",
        )
        self.started = False
        self.stopped = False
        self.removed = False
        self.archives = []
        self.executed_commands = []

    def start(self):
        self.started = True

    def put_archive(self, path: str, data: bytes):
        self.archives.append((path, len(data)))

    def exec_run(self, cmd: list, workdir: str = "", demux: bool = True):
        self.executed_commands.append((cmd, workdir))
        return self.exec_result

    def stop(self, timeout: int = 1):
        self.stopped = True

    def remove(self, force: bool = True):
        self.removed = True


class MockImageRegistry:
    """Mock Docker image registry."""
    def __init__(self):
        self.pulled_images = []

    def get(self, image_tag: str):
        return {"Id": f"sha256:{image_tag}"}

    def pull(self, image_tag: str):
        self.pulled_images.append(image_tag)
        return {"Id": f"sha256:{image_tag}"}


class MockDockerClient:
    """Mock Docker SDK client validating security configuration and container lifecycle."""
    def __init__(self, exec_result: Optional[MockDockerExecResult] = None, should_fail_ping: bool = False):
        self.exec_result = exec_result
        self.should_fail_ping = should_fail_ping
        self.images = MockImageRegistry()
        self.created_containers: List[MockContainer] = []

    def ping(self):
        if self.should_fail_ping:
            raise Exception("Docker daemon unreachable at npipe:////./pipe/docker_engine")
        return True

    @property
    def containers(self):
        return self

    def create(self, **kwargs):
        container = MockContainer(create_kwargs=kwargs, exec_result=self.exec_result)
        self.created_containers.append(container)
        return container


@pytest.fixture(autouse=True)
def isolated_storage_dir(tmp_path: Path):
    """Ensure test runs in temporary isolated storage."""
    original_storage = settings.STORAGE_DIR
    temp_storage = tmp_path / "test_docker_storage"
    temp_storage.mkdir(parents=True, exist_ok=True)
    settings.STORAGE_DIR = str(temp_storage)
    yield temp_storage
    settings.STORAGE_DIR = original_storage


def create_authenticated_user(client: TestClient, email: str = "dockertest@example.com") -> dict:
    """Helper to register and login a user."""
    password = "SecurePassword123!"
    client.post("/auth/register", json={
        "full_name": "Docker Test User",
        "email": email,
        "password": password,
    })
    login_res = client.post("/auth/login", json={
        "email": email,
        "password": password,
    })
    token = login_res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def setup_project_with_tests(
    client: TestClient,
    headers: dict,
    files_map: dict,
    name: str = "Test Project",
) -> int:
    """Helper to create project and upload archive with files."""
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
    return project_id


# =========================================================================
# 1. Test Detection Service Unit Tests
# =========================================================================

def test_detect_python_pytest(tmp_path: Path):
    """Verify detection of Python test suite with pytest convention."""
    proj_dir = tmp_path / "py_proj"
    proj_dir.mkdir()
    (proj_dir / "app.py").write_text("def add(a, b): return a + b\n")
    (proj_dir / "test_app.py").write_text("def test_add(): assert add(1, 2) == 3\n")

    plan = TestDetectionService.detect_tests(proj_dir)
    assert plan.detected_language == "python"
    assert plan.detected_framework == "pytest"
    assert plan.status == "ready"
    assert "test_app.py" in plan.test_files
    assert plan.predefined_command == ["python", "-m", "pytest", "-v", "--no-header", "-rA"]


def test_detect_python_unittest(tmp_path: Path):
    """Verify detection of Python test suite with unittest framework."""
    proj_dir = tmp_path / "py_unittest_proj"
    proj_dir.mkdir()
    (proj_dir / "calc.py").write_text("def mul(a, b): return a * b\n")
    (proj_dir / "test_calc.py").write_text(
        "import unittest\nclass CalcTest(unittest.TestCase):\n    def test_mul(self): self.assertEqual(1, 1)\n"
    )

    plan = TestDetectionService.detect_tests(proj_dir)
    assert plan.detected_language == "python"
    assert plan.status == "ready"
    assert "test_calc.py" in plan.test_files


def test_detect_nodejs_npm_test(tmp_path: Path):
    """Verify detection of Node.js project with package.json test script."""
    proj_dir = tmp_path / "node_proj"
    proj_dir.mkdir()
    (proj_dir / "package.json").write_text('{"name": "test-pkg", "scripts": {"test": "jest"}}')
    (proj_dir / "index.test.js").write_text("test('runs', () => { expect(1).toBe(1); });")

    plan = TestDetectionService.detect_tests(proj_dir)
    assert plan.detected_language == "javascript"
    assert plan.detected_framework == "npm-test"
    assert plan.status == "ready"
    assert plan.predefined_command == ["npm", "test"]


def test_detect_java_junit(tmp_path: Path):
    """Verify detection of Java project with JUnit test classes."""
    proj_dir = tmp_path / "java_proj"
    proj_dir.mkdir()
    (proj_dir / "AppTest.java").write_text("public class AppTest { public void testApp() {} }")

    plan = TestDetectionService.detect_tests(proj_dir)
    assert plan.detected_language == "java"
    assert plan.detected_framework == "junit"
    assert plan.status == "ready"


def test_detect_no_tests_found(tmp_path: Path):
    """Verify projects with code but no test suites return no_tests_detected."""
    proj_dir = tmp_path / "clean_no_tests"
    proj_dir.mkdir()
    (proj_dir / "main.py").write_text("print('hello world')\n")

    plan = TestDetectionService.detect_tests(proj_dir)
    assert plan.detected_language == "python"
    assert plan.status == "no_tests_detected"


# =========================================================================
# 2. Docker Sandbox Security Configuration Tests
# =========================================================================

def test_docker_sandbox_security_hardening(tmp_path: Path, monkeypatch):
    """Verify that container creation enforces all required security options."""
    proj_dir = tmp_path / "security_proj"
    proj_dir.mkdir()
    (proj_dir / "test_sec.py").write_text("def test_ok(): pass\n")

    mock_client = MockDockerClient()
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: mock_client)

    result = DockerSandboxService.run_test(
        source_dir=proj_dir,
        language="python",
        command=["python", "-m", "pytest"],
        docker_client=mock_client,
    )

    assert len(mock_client.created_containers) == 1
    container = mock_client.created_containers[0]
    kwargs = container.create_kwargs

    # Assert critical security restrictions
    assert kwargs["network_mode"] == "none", "Network must be completely disabled"
    assert kwargs["privileged"] is False, "Container must not be privileged"
    assert kwargs["cap_drop"] == ["ALL"], "All capabilities must be dropped"
    assert kwargs["security_opt"] == ["no-new-privileges:true"], "no-new-privileges must be enforced"
    assert kwargs["read_only"] is True, "Root filesystem must be read-only"
    assert kwargs["mem_limit"] == "512m", "Memory limit must be enforced"
    assert kwargs["pids_limit"] == 128, "Process limit must be enforced"
    assert kwargs["nano_cpus"] == 1_000_000_000, "CPU ceiling must be 1 CPU"
    assert "/workspace" in kwargs["tmpfs"], "Workspace tmpfs must be mounted"
    assert container.removed is True, "Container must be cleaned up in finally block"
    assert len(container.archives) >= 1, "Files must be copied via tar stream, never host-mounted"


# =========================================================================
# 3. Output Parsing & Truncation Tests
# =========================================================================

def test_parse_pytest_output_counts():
    """Verify parsing of passed, failed, and skipped counts from pytest output."""
    out = "======= 4 passed, 2 failed, 1 skipped in 0.45s ======="
    total, passed, failed, skipped = DockerSandboxService.parse_test_counts(out, "python")
    assert total == 7
    assert passed == 4
    assert failed == 2
    assert skipped == 1


def test_parse_unittest_output_counts():
    """Verify parsing of unittest counts."""
    out = "Ran 5 tests in 0.002s\nFAILED (failures=2, errors=1)"
    total, passed, failed, skipped = DockerSandboxService.parse_test_counts(out, "python")
    assert total == 5
    assert passed == 2
    assert failed == 3


def test_output_truncation_enforced(tmp_path: Path, monkeypatch):
    """Verify that huge stdout/stderr is truncated to DOCKER_MAX_OUTPUT_BYTES."""
    proj_dir = tmp_path / "huge_output_proj"
    proj_dir.mkdir()
    (proj_dir / "test_huge.py").write_text("def test_dummy(): pass\n")

    # Generate 2 MB of output
    huge_bytes = b"X" * (2 * 1024 * 1024)
    exec_res = MockDockerExecResult(exit_code=0, stdout=huge_bytes, stderr=b"")
    mock_client = MockDockerClient(exec_result=exec_res)

    result = DockerSandboxService.run_test(
        source_dir=proj_dir,
        language="python",
        command=["python", "-m", "pytest"],
        docker_client=mock_client,
    )

    assert len(result.stdout.encode("utf-8")) <= settings.DOCKER_MAX_OUTPUT_BYTES + 100
    assert "Output truncated" in result.stdout


# =========================================================================
# 4. Comparison Logic Unit Tests (Task 9)
# =========================================================================

def test_comparison_outcome_improved():
    """Verify comparison marks IMPROVED when failures decrease and passes increase."""
    baseline = TestExecution(tests_total=5, tests_passed=2, tests_failed=3, execution_status="completed")
    patched = TestExecution(tests_total=5, tests_passed=5, tests_failed=0, execution_status="completed")

    outcome = ComparisonService.compare(baseline, patched)
    assert outcome.result == "IMPROVED"
    assert "All 3 previously failing" in outcome.summary


def test_comparison_outcome_regressed():
    """Verify comparison marks REGRESSED when failures increase."""
    baseline = TestExecution(tests_total=5, tests_passed=5, tests_failed=0, execution_status="completed")
    patched = TestExecution(tests_total=5, tests_passed=3, tests_failed=2, execution_status="completed")

    outcome = ComparisonService.compare(baseline, patched)
    assert outcome.result == "REGRESSED"
    assert "Test failures increased" in outcome.summary


def test_comparison_outcome_unchanged():
    """Verify comparison marks UNCHANGED when results are identical with failures."""
    baseline = TestExecution(tests_total=5, tests_passed=3, tests_failed=2, execution_status="completed")
    patched = TestExecution(tests_total=5, tests_passed=3, tests_failed=2, execution_status="completed")

    outcome = ComparisonService.compare(baseline, patched)
    assert outcome.result == "UNCHANGED"


def test_comparison_outcome_timeout_regression():
    """Verify patched timeout when baseline finished is marked REGRESSED."""
    baseline = TestExecution(tests_total=5, tests_passed=3, tests_failed=2, execution_status="completed", timed_out=False)
    patched = TestExecution(tests_total=0, tests_passed=0, tests_failed=0, execution_status="timed_out", timed_out=True)

    outcome = ComparisonService.compare(baseline, patched)
    assert outcome.result == "REGRESSED"
    assert "timeout" in outcome.summary.lower()


# =========================================================================
# 5. REST API Integration Tests (Task 6, 11, 12)
# =========================================================================

def test_run_tests_docker_unavailable_returns_503(client: TestClient, monkeypatch):
    """Verify that when Docker daemon is not running, 503 Service Unavailable is returned."""
    headers = create_authenticated_user(client, "docker_down@example.com")
    project_id = setup_project_with_tests(client, headers, {
        "test_math.py": "def test_ok(): assert 1 == 1\n"
    })

    # Simulate Docker unreachable
    def mock_broken():
        raise DockerUnavailableError("Docker sandbox is unavailable. Install or start Docker Desktop and retry.")

    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", mock_broken)

    res = client.post(f"/projects/{project_id}/test", json={"target": "baseline"}, headers=headers)
    assert res.status_code == 503
    assert "Docker sandbox is unavailable" in res.json()["detail"]


def test_run_tests_baseline_success(client: TestClient, monkeypatch):
    """Verify running tests on original baseline project source."""
    headers = create_authenticated_user(client, "baseline_run@example.com")
    project_id = setup_project_with_tests(client, headers, {
        "calculator.py": "def add(a, b): return a + b\n",
        "test_calculator.py": "def test_add(): assert add(1, 2) == 3\n",
    })

    mock_client = MockDockerClient(exec_result=MockDockerExecResult(
        exit_code=0,
        stdout=b"====== 1 passed in 0.02s ======",
        stderr=b"",
    ))
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: mock_client)

    res = client.post(f"/projects/{project_id}/test", json={"target": "baseline"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["project_id"] == project_id
    assert data["execution_type"] == "baseline"
    assert data["test_result"] == "PASS"
    assert data["tests_passed"] == 1
    assert data["tests_failed"] == 0
    assert data["exit_code"] == 0


def test_run_tests_working_copy_missing_returns_400(client: TestClient, monkeypatch):
    """Verify attempting to run tests on working_copy before applying a fix returns 400."""
    headers = create_authenticated_user(client, "no_working_copy@example.com")
    project_id = setup_project_with_tests(client, headers, {
        "test_dummy.py": "def test_1(): pass\n"
    })

    mock_client = MockDockerClient()
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: mock_client)

    # Working copy has not been created yet
    res = client.post(f"/projects/{project_id}/test", json={"target": "working_copy"}, headers=headers)
    assert res.status_code == 400
    assert "working copy does not exist" in res.json()["detail"].lower()


def test_verify_fix_workflow_success(client: TestClient, monkeypatch):
    """Verify comparative fix verification workflow (Task 12: Baseline vs Patched)."""
    headers = create_authenticated_user(client, "verifier_user@example.com")
    project_id = setup_project_with_tests(client, headers, {
        "buggy.py": "x = unknown_var + 1\n",
        "test_buggy.py": "def test_x(): from buggy import x; assert x == 11\n",
    })

    # Trigger analysis to create Bug record
    analyze_res = client.post(f"/projects/{project_id}/analyze", headers=headers)
    analysis_id = analyze_res.json()["id"]

    db = TestingSessionLocal()
    analysis = db.query(Upload).filter(Upload.project_id == project_id).first().analyses[0]
    bug = analysis.bugs[0]

    # Create and apply AI suggestion
    sugg = AIFixSuggestion(
        bug_id=bug.id,
        explanation="Undefined variable fix",
        root_cause="Missing variable declaration",
        impact="Runtime crash",
        suggested_fix="Define variable",
        corrected_code="x = 10 + 1",
        reasoning="Defines integer value",
        confidence="high",
        model_identifier="test/model",
        status="approved",
    )
    db.add(sugg)
    db.commit()
    db.refresh(sugg)
    sugg_id = sugg.id
    db.close()

    # Apply suggestion to create working copy
    apply_res = client.post(f"/ai-suggestions/{sugg_id}/apply", headers=headers)
    assert apply_res.status_code == 200

    # Mock Docker: baseline fails, patched passes!
    call_count = 0

    class SequentialMockDockerClient(MockDockerClient):
        def create(self, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                # Baseline run output: 1 failed
                res = MockDockerExecResult(exit_code=1, stdout=b"====== 1 failed in 0.05s ======", stderr=b"")
            else:
                # Patched run output: 1 passed
                res = MockDockerExecResult(exit_code=0, stdout=b"====== 1 passed in 0.05s ======", stderr=b"")
            container = MockContainer(create_kwargs=kwargs, exec_result=res)
            self.created_containers.append(container)
            return container

    seq_client = SequentialMockDockerClient()
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: seq_client)

    # Verify fix
    verify_res = client.post(f"/projects/{project_id}/verify-fix/{sugg_id}", headers=headers)
    assert verify_res.status_code == 200
    report = verify_res.json()
    assert report["test_result"] == "IMPROVED"
    assert "previously failing" in report["summary"].lower()
    assert report["baseline"]["tests_failed"] == 1
    assert report["patched"]["tests_passed"] == 1


def test_cannot_verify_unapplied_suggestion(client: TestClient, monkeypatch):
    """Verify attempting to verify a pending or rejected suggestion returns 400."""
    headers = create_authenticated_user(client, "unapplied_verify@example.com")
    project_id = setup_project_with_tests(client, headers, {
        "buggy.py": "x = unknown_var + 1\n",
        "test_buggy.py": "def test_x(): pass\n",
    })

    client.post(f"/projects/{project_id}/analyze", headers=headers)
    db = TestingSessionLocal()
    upload = db.query(Upload).filter(Upload.project_id == project_id).first()
    bug = upload.analyses[0].bugs[0]
    sugg = AIFixSuggestion(
        bug_id=bug.id,
        explanation="Unapplied fix",
        root_cause="Test",
        impact="Test",
        suggested_fix="Test",
        corrected_code="x = 10",
        reasoning="Test",
        confidence="high",
        model_identifier="test/model",
        status="pending_review",  # NOT applied!
    )
    db.add(sugg)
    db.commit()
    db.refresh(sugg)
    sugg_id = sugg.id
    db.close()

    mock_client = MockDockerClient()
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: mock_client)

    res = client.post(f"/projects/{project_id}/verify-fix/{sugg_id}", headers=headers)
    assert res.status_code == 400
    assert "applied" in res.json()["detail"].lower()


def test_execution_history_and_pagination(client: TestClient, monkeypatch):
    """Verify execution history listing, pagination, and detail lookup."""
    headers = create_authenticated_user(client, "history_runs@example.com")
    project_id = setup_project_with_tests(client, headers, {
        "test_calc.py": "def test_ok(): pass\n"
    })

    mock_client = MockDockerClient(exec_result=MockDockerExecResult(
        exit_code=0,
        stdout=b"====== 2 passed in 0.02s ======",
        stderr=b"",
    ))
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: mock_client)

    # Trigger 2 baseline runs
    client.post(f"/projects/{project_id}/test", json={"target": "baseline"}, headers=headers)
    client.post(f"/projects/{project_id}/test", json={"target": "baseline"}, headers=headers)

    # Fetch history
    history_res = client.get(f"/projects/{project_id}/test-runs?page=1&page_size=10", headers=headers)
    assert history_res.status_code == 200
    data = history_res.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    exec_id = data["items"][0]["execution_id"]

    # Fetch individual detail
    detail_res = client.get(f"/test-runs/{exec_id}", headers=headers)
    assert detail_res.status_code == 200
    assert detail_res.json()["execution_id"] == exec_id
    assert detail_res.json()["test_result"] == "PASS"


def test_unauthorized_user_cannot_access_or_run_tests(client: TestClient, monkeypatch):
    """Verify cross-user authorization boundaries on test runs and history."""
    user1_headers = create_authenticated_user(client, "owner_runner@example.com")
    user2_headers = create_authenticated_user(client, "stranger_runner@example.com")

    project_id = setup_project_with_tests(client, user1_headers, {
        "test_secure.py": "def test_sec(): pass\n"
    })

    mock_client = MockDockerClient()
    monkeypatch.setattr("app.services.docker.docker_sandbox_service.get_docker_client", lambda: mock_client)

    # User 2 attempts to run test on User 1's project -> 404
    assert client.post(f"/projects/{project_id}/test", json={"target": "baseline"}, headers=user2_headers).status_code == 404

    # User 1 runs test
    run_res = client.post(f"/projects/{project_id}/test", json={"target": "baseline"}, headers=user1_headers)
    assert run_res.status_code == 200
    exec_id = run_res.json()["execution_id"]

    # User 2 attempts to get history -> 404
    assert client.get(f"/projects/{project_id}/test-runs", headers=user2_headers).status_code == 404

    # User 2 attempts to get detail by execution_id -> 404
    assert client.get(f"/test-runs/{exec_id}", headers=user2_headers).status_code == 404
