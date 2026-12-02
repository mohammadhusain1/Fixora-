"""
Docker Sandbox Testing & Verification Router for FIXORA (Step 8).
Exposes authenticated endpoints for:
- Triggering sandboxed test execution on project working copies or baselines
- Verifying applied AI fix suggestions (Baseline vs Patched comparative testing)
- Listing historical test execution runs with pagination
- Retrieving detailed execution results and metrics
"""
import logging
from typing import Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import User
from app.schemas.test_execution import (
    PaginatedTestRunsResponse,
    TestExecutionResponse,
    TestRunRequest,
    VerificationReportResponse,
)
from app.security.authentication import get_current_user
from app.services.ai.ai_service import AIService
from app.services.docker import (
    ConcurrencyLimitExceededError,
    DockerSandboxError,
    DockerUnavailableError,
    ExecutionService,
    ImageNotFoundError,
    InvalidProjectStateError,
    TimeoutExecutionError,
)
from app.services.project_service import ProjectService

logger = logging.getLogger("fixora.routes.docker_testing")

router = APIRouter(tags=["Docker Sandbox Testing"])


@router.post(
    "/projects/{project_id}/test",
    response_model=Union[VerificationReportResponse, TestExecutionResponse],
    status_code=status.HTTP_200_OK,
    summary="Execute Sandboxed Tests on Project",
    responses={
        200: {"description": "Test execution completed inside Docker sandbox"},
        400: {"description": "Invalid project state or missing working copy"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or unauthorized"},
        429: {"description": "Concurrent sandbox execution capacity exceeded"},
        503: {"description": "Docker sandbox daemon or runtime image unavailable"},
        504: {"description": "Sandbox test execution timed out"},
    },
)
async def run_project_tests(
    project_id: int,
    payload: Optional[TestRunRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Execute tests inside an isolated, secure Docker sandbox:
    - Enforces project ownership
    - Never mounts host directories or Docker socket
    - Supports target='working_copy' (default) or target='baseline'
    - If suggestion_id is provided, automatically executes full verification workflow
      (Baseline test vs Patched working copy comparison)
    """
    project = ProjectService.get_project_by_id(db=db, project_id=project_id, user_id=current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    req_target = payload.target if payload else "working_copy"
    suggestion_id = payload.suggestion_id if payload else None

    try:
        if suggestion_id:
            # Verify specific fix suggestion
            suggestion = AIService.get_suggestion_by_id(db=db, suggestion_id=suggestion_id)
            if not suggestion or suggestion.bug.analysis.project_id != project.id:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="AI suggestion not found in this project",
                )
            report = await ExecutionService.verify_fix(
                db=db,
                project=project,
                suggestion=suggestion,
                user_id=current_user.id,
            )
            return VerificationReportResponse(
                project_id=project.id,
                suggestion_id=suggestion.id,
                test_result=report["test_result"],
                summary=report["summary"],
                baseline=TestExecutionResponse.model_validate(report["baseline"]),
                patched=TestExecutionResponse.model_validate(report["patched"]),
                metrics=report["metrics"],
            )
        else:
            # Standard test execution on target workspace
            exec_record = await ExecutionService.run_project_test(
                db=db,
                project=project,
                user_id=current_user.id,
                target=req_target,
            )
            return TestExecutionResponse.model_validate(exec_record)

    except DockerUnavailableError as exc:
        logger.warning("Docker unavailable: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except ImageNotFoundError as exc:
        logger.warning("Image missing: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except ConcurrencyLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
    except InvalidProjectStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except TimeoutExecutionError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        )
    except DockerSandboxError as exc:
        logger.error("Sandbox error: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Docker sandbox execution failed: {str(exc)}",
        )


@router.post(
    "/projects/{project_id}/verify-fix/{suggestion_id}",
    response_model=VerificationReportResponse,
    status_code=status.HTTP_200_OK,
    summary="Verify Applied AI Fix via Comparative Testing",
    responses={
        200: {"description": "Fix verification report generated (Baseline vs Patched)"},
        400: {"description": "Fix suggestion is not applied or invalid project state"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project or suggestion not found"},
        503: {"description": "Docker sandbox daemon unavailable"},
    },
)
async def verify_applied_fix(
    project_id: int,
    suggestion_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VerificationReportResponse:
    """
    Dedicated endpoint to verify whether an applied AI fix resolves detected defects:
    - Runs baseline test suite on original source in Docker
    - Runs patched test suite on modified working copy in Docker
    - Compares outcomes: IMPROVED, REGRESSED, UNCHANGED, PASS, FAIL, INCONCLUSIVE, BLOCKED
    - Requires fix suggestion to be in 'applied' status
    """
    project = ProjectService.get_project_by_id(db=db, project_id=project_id, user_id=current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    suggestion = AIService.get_suggestion_by_id(db=db, suggestion_id=suggestion_id)
    if not suggestion or suggestion.bug.analysis.project_id != project.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI fix suggestion not found in this project",
        )

    try:
        report = await ExecutionService.verify_fix(
            db=db,
            project=project,
            suggestion=suggestion,
            user_id=current_user.id,
        )
        return VerificationReportResponse(
            project_id=project.id,
            suggestion_id=suggestion.id,
            test_result=report["test_result"],
            summary=report["summary"],
            baseline=TestExecutionResponse.model_validate(report["baseline"]),
            patched=TestExecutionResponse.model_validate(report["patched"]),
            metrics=report["metrics"],
        )
    except DockerUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except InvalidProjectStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except ConcurrencyLimitExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
    except DockerSandboxError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        )


@router.get(
    "/projects/{project_id}/test-runs",
    response_model=PaginatedTestRunsResponse,
    status_code=status.HTTP_200_OK,
    summary="List Test Execution Runs for Project",
    responses={
        200: {"description": "Paginated test run history"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or unauthorized"},
    },
)
def get_project_test_runs(
    project_id: int,
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    execution_type: Optional[str] = Query(None, description="Filter by type: baseline, patched, verification"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedTestRunsResponse:
    """
    Retrieve paginated test execution history for a project:
    - Enforces ownership
    - Sorted newest first
    - Outputs are safely bounded
    """
    project = ProjectService.get_project_by_id(db=db, project_id=project_id, user_id=current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    items, total = ExecutionService.get_project_test_runs(
        db=db,
        project_id=project_id,
        page=page,
        page_size=page_size,
        execution_type=execution_type,
    )
    return PaginatedTestRunsResponse(
        total=total,
        page=page,
        page_size=page_size,
        items=[TestExecutionResponse.model_validate(it) for it in items],
    )


@router.get(
    "/test-runs/{execution_id}",
    response_model=TestExecutionResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Detailed Test Execution Record",
    responses={
        200: {"description": "Detailed test execution record"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Execution run not found or unauthorized"},
    },
)
def get_test_run_detail(
    execution_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TestExecutionResponse:
    """
    Fetch a single test execution run by its execution_id UUID:
    - Verifies ownership through project hierarchy
    - Returns full output and comparison metadata
    """
    test_run = ExecutionService.get_test_run_by_execution_id(db=db, execution_id=execution_id)
    if not test_run or not test_run.project or test_run.project.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test execution run not found",
        )

    return TestExecutionResponse.model_validate(test_run)
