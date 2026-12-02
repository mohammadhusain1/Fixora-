"""
AI Bug Explanation and Fix Suggestion Router for FIXORA.
Exposes endpoints for:
- Triggering AI-assisted review of analysis findings
- Querying generated fix suggestions for an analysis
- Fetching individual fix suggestions by identifier
"""
from datetime import datetime, timezone
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import User
from app.schemas.ai_review import (
    AIFixSuggestionResponse,
    AIReviewSummaryResponse,
    AppliedFixResponse,
    ApplyFixResultResponse,
    FixReviewActionResponse,
    RejectSuggestionRequest,
)
from app.security.authentication import get_current_user
from app.services.ai.ai_service import AIService
from app.services.ai.base_provider import (
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
)
from app.services.code_analysis.orchestrator import AnalysisService
from app.services.patch_service import (
    PatchAmbiguousError,
    PatchConflictError,
    PatchError,
    PatchSecurityError,
    PatchService,
    TargetFileNotFoundError,
)
from app.services.project_service import ProjectService

logger = logging.getLogger("fixora.routes.ai_review")

router = APIRouter(tags=["AI Fix Suggestions"])


@router.post(
    "/analyses/{analysis_id}/ai-review",
    response_model=AIReviewSummaryResponse,
    status_code=status.HTTP_200_OK,
    summary="Generate AI Bug Explanations and Fix Suggestions",
    responses={
        200: {"description": "AI review completed and fix suggestions saved"},
        400: {"description": "Invalid request or unconfigured AI parameters"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Analysis not found or not owned by user"},
        429: {"description": "AI provider rate limit reached"},
        503: {"description": "AI provider service unavailable or unconfigured API key"},
    },
)
async def request_ai_review(
    analysis_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AIReviewSummaryResponse:
    """
    Trigger AI-powered bug analysis and fix generation for an analysis run:
    - Verifies analysis ownership
    - Redacts sensitive credentials before transmitting code context to LLM
    - Generates explanations, root-cause analysis, and safe fix suggestions
    - Deduplicates against existing suggestions to prevent repeat API costs
    - Saves suggestions in SQLite for subsequent user review
    """
    analysis = AnalysisService.get_analysis_by_id(db=db, analysis_id=analysis_id)
    if not analysis or not analysis.project or analysis.project.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )

    try:
        summary = await AIService.review_analysis_bugs(db=db, analysis=analysis)
        return summary
    except AIRateLimitError as exc:
        logger.warning("AI rate limit encountered for analysis id=%s: %s", analysis_id, exc)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        )
    except AITimeoutError as exc:
        logger.warning("AI timeout for analysis id=%s: %s", analysis_id, exc)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(exc),
        )
    except AIProviderError as exc:
        logger.warning("AI provider error for analysis id=%s: %s", analysis_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except Exception as exc:
        logger.error("Unexpected error during AI review of analysis id=%s: %s", analysis_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI review execution failed: {str(exc)}",
        )


@router.get(
    "/analyses/{analysis_id}/ai-suggestions",
    response_model=List[AIFixSuggestionResponse],
    status_code=status.HTTP_200_OK,
    summary="List AI Fix Suggestions for Analysis",
    responses={
        200: {"description": "List of stored AI fix suggestions"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Analysis not found or not owned by user"},
    },
)
def get_analysis_ai_suggestions(
    analysis_id: int,
    bug_id: Optional[int] = Query(None, description="Filter suggestions by associated bug ID"),
    suggestion_status: Optional[str] = Query(None, alias="status", description="Filter by status: pending_review, approved, rejected"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[AIFixSuggestionResponse]:
    """
    Retrieve stored AI fix suggestions for an analysis run:
    - Enforces ownership verification
    - Supports filtering by specific bug ID and review status
    """
    analysis = AnalysisService.get_analysis_by_id(db=db, analysis_id=analysis_id)
    if not analysis or not analysis.project or analysis.project.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )

    suggestions = AIService.get_analysis_suggestions(
        db=db,
        analysis_id=analysis_id,
        bug_id=bug_id,
        status=suggestion_status,
    )
    return [AIFixSuggestionResponse.model_validate(s) for s in suggestions]


@router.get(
    "/ai-suggestions/{suggestion_id}",
    response_model=AIFixSuggestionResponse,
    status_code=status.HTTP_200_OK,
    summary="Get AI Fix Suggestion Details by ID",
    responses={
        200: {"description": "Detailed AI fix suggestion"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Suggestion not found or not owned by user"},
    },
)
def get_ai_suggestion(
    suggestion_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AIFixSuggestionResponse:
    """
    Fetch an individual AI fix suggestion by ID:
    - Verifies ownership through the associated bug, analysis, and project
    """
    suggestion = AIService.get_suggestion_by_id(db=db, suggestion_id=suggestion_id)
    if (
        not suggestion
        or not suggestion.bug
        or not suggestion.bug.analysis
        or not suggestion.bug.analysis.project
        or suggestion.bug.analysis.project.user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI suggestion not found",
        )

    return AIFixSuggestionResponse.model_validate(suggestion)


@router.post(
    "/ai-suggestions/{suggestion_id}/approve",
    response_model=FixReviewActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Approve AI Fix Suggestion",
    responses={
        200: {"description": "Fix suggestion approved successfully"},
        400: {"description": "Invalid status transition (e.g. already approved, rejected, or applied)"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Suggestion not found or not owned by user"},
    },
)
def approve_ai_suggestion(
    suggestion_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FixReviewActionResponse:
    """
    Approve an AI fix suggestion:
    - Verifies suggestion ownership
    - Enforces lifecycle: only 'pending_review' suggestions may be approved
    - Records reviewer ID and approval timestamp
    - Approval does NOT apply the fix automatically
    """
    suggestion = AIService.get_suggestion_by_id(db=db, suggestion_id=suggestion_id)
    if (
        not suggestion
        or not suggestion.bug
        or not suggestion.bug.analysis
        or not suggestion.bug.analysis.project
        or suggestion.bug.analysis.project.user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI suggestion not found",
        )

    if suggestion.status == "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Suggestion is already approved",
        )
    if suggestion.status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot approve an already rejected suggestion",
        )
    if suggestion.status in ("applied", "apply_failed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot approve suggestion with status '{suggestion.status}'",
        )
    if suggestion.status != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only pending suggestions may be approved (current: '{suggestion.status}')",
        )

    now = datetime.now(timezone.utc)
    suggestion.status = "approved"
    suggestion.reviewed_by = current_user.id
    suggestion.reviewed_at = now
    suggestion.updated_at = now
    db.commit()
    db.refresh(suggestion)

    logger.info("AI suggestion id=%s approved by user id=%s", suggestion_id, current_user.id)
    return FixReviewActionResponse(
        message="AI fix suggestion approved successfully",
        suggestion=AIFixSuggestionResponse.model_validate(suggestion),
    )


@router.post(
    "/ai-suggestions/{suggestion_id}/reject",
    response_model=FixReviewActionResponse,
    status_code=status.HTTP_200_OK,
    summary="Reject AI Fix Suggestion",
    responses={
        200: {"description": "Fix suggestion rejected successfully"},
        400: {"description": "Invalid status transition (e.g. already rejected, approved, or applied)"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Suggestion not found or not owned by user"},
    },
)
def reject_ai_suggestion(
    suggestion_id: int,
    payload: Optional[RejectSuggestionRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FixReviewActionResponse:
    """
    Reject an AI fix suggestion:
    - Verifies suggestion ownership
    - Enforces lifecycle: only 'pending_review' suggestions may be rejected
    - Records reviewer ID, timestamp, and optional rejection reason
    - Rejected suggestions can never be applied
    """
    suggestion = AIService.get_suggestion_by_id(db=db, suggestion_id=suggestion_id)
    if (
        not suggestion
        or not suggestion.bug
        or not suggestion.bug.analysis
        or not suggestion.bug.analysis.project
        or suggestion.bug.analysis.project.user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI suggestion not found",
        )

    if suggestion.status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Suggestion is already rejected",
        )
    if suggestion.status == "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot reject an already approved suggestion",
        )
    if suggestion.status in ("applied", "apply_failed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot reject suggestion with status '{suggestion.status}'",
        )
    if suggestion.status != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only pending suggestions may be rejected (current: '{suggestion.status}')",
        )

    now = datetime.now(timezone.utc)
    suggestion.status = "rejected"
    suggestion.reviewed_by = current_user.id
    suggestion.reviewed_at = now
    suggestion.rejection_reason = payload.reason if payload else None
    suggestion.updated_at = now
    db.commit()
    db.refresh(suggestion)

    logger.info("AI suggestion id=%s rejected by user id=%s", suggestion_id, current_user.id)
    return FixReviewActionResponse(
        message="AI fix suggestion rejected successfully",
        suggestion=AIFixSuggestionResponse.model_validate(suggestion),
    )


@router.post(
    "/ai-suggestions/{suggestion_id}/apply",
    response_model=ApplyFixResultResponse,
    status_code=status.HTTP_200_OK,
    summary="Safely Apply Approved AI Fix to Workspace",
    responses={
        200: {"description": "Fix successfully applied to isolated workspace copy"},
        400: {"description": "Invalid status, security violation, or missing replacement code"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Suggestion or target file not found"},
        409: {"description": "File content changed or ambiguous patch context"},
    },
)
def apply_ai_suggestion(
    suggestion_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApplyFixResultResponse:
    """
    Safely apply an approved AI fix suggestion:
    - Verifies ownership through project hierarchy
    - Requires 'approved' status (rejects pending, rejected, and already applied)
    - Operates strictly on an isolated workspace copy, preserving original uploads intact
    - Validates path confinement (blocks traversals, absolute paths, and symlinks)
    - Verifies target file content has not changed since analysis
    - Disambiguates placement using line numbers when snippets repeat
    - Writes atomically to eliminate partial-write corruption
    - Records audit history in applied_fixes table
    """
    suggestion = AIService.get_suggestion_by_id(db=db, suggestion_id=suggestion_id)
    if (
        not suggestion
        or not suggestion.bug
        or not suggestion.bug.analysis
        or not suggestion.bug.analysis.project
        or suggestion.bug.analysis.project.user_id != current_user.id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="AI suggestion not found",
        )

    if suggestion.status == "applied":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Suggestion has already been applied",
        )
    if suggestion.status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Rejected suggestions cannot be applied",
        )
    if suggestion.status == "pending_review":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Suggestion must be approved before application",
        )
    if suggestion.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only approved suggestions may be applied (current status: '{suggestion.status}')",
        )

    try:
        applied_fix = PatchService.apply_patch(
            db=db,
            suggestion=suggestion,
            user_id=current_user.id,
        )
        return ApplyFixResultResponse(
            message="Fix applied successfully to project workspace",
            suggestion_id=suggestion.id,
            project_id=suggestion.bug.analysis.project_id,
            target_file=applied_fix.target_file,
            status=applied_fix.status,
            original_content_hash=applied_fix.original_content_hash,
            patched_content_hash=applied_fix.patched_content_hash,
            applied_at=applied_fix.applied_at,
            applied_fix_id=applied_fix.id,
        )
    except TargetFileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except (PatchConflictError, PatchAmbiguousError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        )
    except PatchSecurityError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except PatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.error("Unexpected error applying patch for suggestion %s: %s", suggestion_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Fix application encountered an unexpected error: {str(exc)}",
        )


@router.get(
    "/projects/{project_id}/applied-fixes",
    response_model=List[AppliedFixResponse],
    status_code=status.HTTP_200_OK,
    summary="List Applied Fixes and Change History for Project",
    tags=["Projects", "AI Fix Suggestions"],
    responses={
        200: {"description": "List of applied fix history records"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
def get_project_applied_fixes(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[AppliedFixResponse]:
    """
    Retrieve change history and applied fixes for a project:
    - Enforces project ownership
    - Exposes relative file paths only (never absolute filesystem locations)
    - Returns audit status, content hashes, applied timestamp, and reviewer
    """
    project = ProjectService.get_project_by_id(db=db, project_id=project_id, user_id=current_user.id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    fixes = PatchService.get_applied_fixes_for_project(db=db, project_id=project_id)
    return [AppliedFixResponse.model_validate(f) for f in fixes]
