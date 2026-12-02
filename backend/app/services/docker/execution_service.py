"""
Test Execution and Fix Verification Orchestration Service for FIXORA (Step 8).
Coordinates baseline testing, patched working-copy testing, fix verification workflows,
concurrency limits, and persistent audit logging into SQLite.
"""
import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import uuid

from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import AIFixSuggestion, Project, TestExecution, Upload
from app.services.docker.comparison_service import ComparisonOutcome, ComparisonService
from app.services.docker.docker_sandbox_service import (
    DockerSandboxError,
    DockerSandboxService,
    DockerUnavailableError,
    ExecutionResult,
)
from app.services.docker.test_detection_service import TestDetectionService, TestPlan
from app.services.patch_service import PatchService

logger = logging.getLogger("fixora.services.docker.execution")


class ConcurrencyLimitExceededError(DockerSandboxError):
    """Raised when active concurrent sandbox executions exceed server capacity."""
    pass


class InvalidProjectStateError(DockerSandboxError):
    """Raised when project has no upload, no working copy, or invalid fix status."""
    pass


class ExecutionService:
    """Service orchestrating sandboxed test runs, fix verification, and result persistence."""

    _concurrency_lock = asyncio.Semaphore(settings.DOCKER_MAX_CONCURRENT_RUNS)
    _active_runs_count = 0

    @classmethod
    async def acquire_slot(cls):
        """Acquire execution concurrency slot or raise error if at capacity."""
        if cls._concurrency_lock.locked() and cls._active_runs_count >= settings.DOCKER_MAX_CONCURRENT_RUNS:
            raise ConcurrencyLimitExceededError("Server sandbox capacity reached. Please retry in a few moments.")
        await cls._concurrency_lock.acquire()
        cls._active_runs_count += 1

    @classmethod
    def release_slot(cls):
        """Release execution concurrency slot."""
        cls._active_runs_count = max(0, cls._active_runs_count - 1)
        cls._concurrency_lock.release()

    @classmethod
    async def run_project_test(
        cls,
        db: Session,
        project: Project,
        user_id: int,
        target: str = "working_copy",
        associated_suggestion_id: Optional[int] = None,
        baseline_execution_id: Optional[str] = None,
        execution_type: Optional[str] = None,
        docker_client: Optional[Any] = None,
    ) -> TestExecution:
        """
        Execute sandboxed tests for a project against either 'working_copy' or 'baseline'.
        """
        # Validate that project has an upload
        if not project.uploads:
            raise InvalidProjectStateError("Project has no uploaded archive. Upload project files before running tests.")

        latest_upload = project.uploads[0]  # Ordered by desc(uploaded_at)

        # Resolve target source directory
        if target == "baseline":
            if not latest_upload.extracted_path:
                raise InvalidProjectStateError("Original project extraction path not found.")
            source_dir = Path(latest_upload.extracted_path).resolve()
            run_type = execution_type or "baseline"
        elif target == "working_copy":
            workspace_dir = PatchService.get_workspace_dir(project.id, latest_upload.id)
            if not workspace_dir.exists():
                raise InvalidProjectStateError(
                    "Project working copy does not exist. An approved fix must be applied first, "
                    "or run tests with target='baseline'."
                )
            source_dir = workspace_dir.resolve()
            run_type = execution_type or "patched"
        else:
            raise InvalidProjectStateError(f"Invalid target '{target}'. Must be 'working_copy' or 'baseline'.")

        if not source_dir.exists() or not source_dir.is_dir():
            raise InvalidProjectStateError(f"Target directory does not exist: {source_dir}")

        # Step 1: Detect test plan
        test_plan: TestPlan = TestDetectionService.detect_tests(source_dir)

        exec_uuid = str(uuid.uuid4())
        now = datetime.now(timezone.utc)

        # Handle cases where no tests are found or language is unsupported
        if test_plan.status in ("no_tests_detected", "unsupported_language"):
            test_exec = TestExecution(
                execution_id=exec_uuid,
                user_id=user_id,
                project_id=project.id,
                associated_suggestion_id=associated_suggestion_id,
                baseline_execution_id=baseline_execution_id,
                execution_type=run_type,
                detected_language=test_plan.detected_language,
                test_framework=test_plan.detected_framework,
                test_command_identifier=test_plan.command_identifier,
                execution_status="blocked" if test_plan.status == "unsupported_language" else "completed",
                test_result="BLOCKED" if test_plan.status == "unsupported_language" else "INCONCLUSIVE",
                tests_total=0,
                tests_passed=0,
                tests_failed=0,
                tests_skipped=0,
                error_message=test_plan.message,
                started_at=now,
                completed_at=now,
            )
            db.add(test_exec)
            db.commit()
            db.refresh(test_exec)
            return test_exec

        # Step 2: Acquire execution slot
        await cls.acquire_slot()
        try:
            # Step 3: Run test in Docker sandbox
            exec_result: ExecutionResult = DockerSandboxService.run_test(
                source_dir=source_dir,
                language=test_plan.detected_language,
                command=test_plan.predefined_command,
                timeout_seconds=settings.DOCKER_TIMEOUT_SECONDS,
                docker_client=docker_client,
            )
        finally:
            cls.release_slot()

        # Step 4: Determine initial test outcome
        if exec_result.timed_out:
            exec_status = "timed_out"
            test_outcome = "FAIL"
        elif exec_result.error_message:
            exec_status = "failed"
            test_outcome = "INCONCLUSIVE"
        elif exec_result.tests_total == 0:
            exec_status = "completed"
            test_outcome = "INCONCLUSIVE"
        elif exec_result.tests_failed == 0 and exec_result.exit_code == 0:
            exec_status = "completed"
            test_outcome = "PASS"
        else:
            exec_status = "completed"
            test_outcome = "FAIL"

        completed_time = datetime.now(timezone.utc)

        # Step 5: Save execution record in database
        test_exec = TestExecution(
            execution_id=exec_uuid,
            user_id=user_id,
            project_id=project.id,
            associated_suggestion_id=associated_suggestion_id,
            baseline_execution_id=baseline_execution_id,
            execution_type=run_type,
            detected_language=test_plan.detected_language,
            test_framework=test_plan.detected_framework,
            test_command_identifier=test_plan.command_identifier,
            execution_status=exec_status,
            test_result=test_outcome,
            tests_total=exec_result.tests_total,
            tests_passed=exec_result.tests_passed,
            tests_failed=exec_result.tests_failed,
            tests_skipped=exec_result.tests_skipped,
            exit_code=exec_result.exit_code,
            stdout=exec_result.stdout,
            stderr=exec_result.stderr,
            duration_ms=exec_result.duration_ms,
            timed_out=exec_result.timed_out,
            resource_limit_events=exec_result.resource_limit_events,
            error_message=exec_result.error_message,
            started_at=now,
            completed_at=completed_time,
        )
        db.add(test_exec)
        db.commit()
        db.refresh(test_exec)
        return test_exec

    @classmethod
    async def verify_fix(
        cls,
        db: Session,
        project: Project,
        suggestion: AIFixSuggestion,
        user_id: int,
        docker_client: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Fix verification workflow (Task 12):
        1. Confirms suggestion is in 'applied' status.
        2. Runs baseline test on original extracted source.
        3. Runs patched test on modified working copy.
        4. Compares outcomes using ComparisonService.
        5. Persists comparative verdict in database.
        """
        if suggestion.status != "applied":
            raise InvalidProjectStateError(
                f"Fix suggestion must be in 'applied' status to verify (current: '{suggestion.status}'). "
                f"Only approved and applied fixes can be tested for verification."
            )

        # Step 1: Run baseline test on original extracted source
        baseline_exec: TestExecution = await cls.run_project_test(
            db=db,
            project=project,
            user_id=user_id,
            target="baseline",
            associated_suggestion_id=suggestion.id,
            execution_type="baseline",
            docker_client=docker_client,
        )

        # Step 2: Run patched test on isolated working copy
        patched_exec: TestExecution = await cls.run_project_test(
            db=db,
            project=project,
            user_id=user_id,
            target="working_copy",
            associated_suggestion_id=suggestion.id,
            baseline_execution_id=baseline_exec.execution_id,
            execution_type="patched",
            docker_client=docker_client,
        )

        # Step 3: Compare results
        comparison: ComparisonOutcome = ComparisonService.compare(baseline_exec, patched_exec)

        # Update patched execution with comparative result and summary
        patched_exec.test_result = comparison.result
        patched_exec.comparison_summary = comparison.summary
        db.commit()
        db.refresh(patched_exec)

        return {
            "project_id": project.id,
            "suggestion_id": suggestion.id,
            "test_result": comparison.result,
            "summary": comparison.summary,
            "baseline": baseline_exec,
            "patched": patched_exec,
            "metrics": comparison.metrics,
        }

    @staticmethod
    def get_project_test_runs(
        db: Session,
        project_id: int,
        page: int = 1,
        page_size: int = 20,
        execution_type: Optional[str] = None,
    ) -> Tuple[List[TestExecution], int]:
        """Fetch paginated test execution records for a project ordered newest first."""
        query = db.query(TestExecution).filter(TestExecution.project_id == project_id)
        if execution_type:
            query = query.filter(TestExecution.execution_type == execution_type)

        total = query.count()
        offset = max(0, (page - 1) * page_size)
        items = query.order_by(TestExecution.started_at.desc()).offset(offset).limit(page_size).all()
        return items, total

    @staticmethod
    def get_test_run_by_execution_id(
        db: Session,
        execution_id: str,
    ) -> Optional[TestExecution]:
        """Retrieve a specific test execution run by its UUID."""
        return db.query(TestExecution).filter(TestExecution.execution_id == execution_id).first()
