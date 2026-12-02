"""
Static Code Analysis Router for FIXORA.
Exposes endpoints for:
- Triggering static code analysis on uploaded projects
- Retrieving analysis summary metrics and status
- Querying and filtering detected bugs by severity and tool
"""
import logging
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Analysis, Upload, User
from app.schemas.analysis import AnalysisResponse, BugResponse
from app.security.authentication import get_current_user
from app.services.code_analysis.orchestrator import AnalysisService
from app.services.project_service import ProjectService

logger = logging.getLogger("fixora.routes.analysis")

router = APIRouter(tags=["Analysis"])


@router.post(
    "/projects/{project_id}/analyze",
    response_model=AnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start Static Code Analysis for Project",
    responses={
        201: {"description": "Static code analysis completed successfully"},
        400: {"description": "No extracted archive available or project cannot be analyzed"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
def analyze_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AnalysisResponse:
    """
    Trigger static code analysis for a project's latest extracted files:
    - Verifies project ownership
    - Requires a successfully extracted ZIP upload
    - Executes Python AST parser, Ruff, and Bandit
    - Aggregates issues, classifies severity, and records metrics
    """
    project = ProjectService.get_project_by_id(
        db=db,
        project_id=project_id,
        user_id=current_user.id,
    )
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    # Find the latest successfully extracted upload
    latest_upload = db.query(Upload).filter(
        Upload.project_id == project_id,
        Upload.upload_status == "extracted"
    ).order_by(Upload.uploaded_at.desc()).first()

    if not latest_upload or not latest_upload.extracted_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Project has no successfully extracted files to analyze. Please upload a project ZIP archive first.",
        )

    extracted_dir = Path(latest_upload.extracted_path)
    if not extracted_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Extracted project directory is missing on server storage.",
        )

    try:
        analysis = AnalysisService.run_analysis(
            db=db,
            project_id=project.id,
            upload_id=latest_upload.id,
            extracted_root=extracted_dir,
        )
        return analysis
    except Exception as exc:
        logger.error("Analysis execution failed for project id=%s: %s", project_id, exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Static code analysis failed: {str(exc)}",
        )


@router.get(
    "/analyses/{analysis_id}",
    response_model=AnalysisResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Analysis Run Summary",
    responses={
        200: {"description": "Analysis summary metrics and execution status"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Analysis not found or not owned by user"},
    },
)
def get_analysis_summary(
    analysis_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AnalysisResponse:
    """
    Retrieve summary metrics and status of a specific static analysis run:
    - Enforces project ownership verification through analysis relationship
    - Returns file counts, total issues, and Critical/High/Medium/Low counts
    """
    analysis = AnalysisService.get_analysis_by_id(db=db, analysis_id=analysis_id)
    if not analysis or not analysis.project or analysis.project.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )
    return analysis


@router.get(
    "/analyses/{analysis_id}/bugs",
    response_model=List[BugResponse],
    status_code=status.HTTP_200_OK,
    summary="Get Bugs Detected in Analysis Run",
    responses={
        200: {"description": "List of detected bugs matching optional filter criteria"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Analysis not found or not owned by user"},
    },
)
def get_analysis_bugs(
    analysis_id: int,
    severity: Optional[str] = Query(
        None,
        description="Filter by severity level: Critical, High, Medium, Low",
        examples=["Critical", "High"]
    ),
    tool_name: Optional[str] = Query(
        None,
        description="Filter by detection tool: ast, ruff, bandit",
        examples=["ast", "ruff", "bandit"]
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[BugResponse]:
    """
    Retrieve individual bugs, defects, and security vulnerabilities detected in an analysis:
    - Enforces ownership verification
    - Supports filtering by severity (Critical, High, Medium, Low)
    - Supports filtering by tool (ast, ruff, bandit)
    """
    analysis = AnalysisService.get_analysis_by_id(db=db, analysis_id=analysis_id)
    if not analysis or not analysis.project or analysis.project.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Analysis not found",
        )

    bugs = AnalysisService.get_bugs(
        db=db,
        analysis_id=analysis_id,
        severity=severity,
        tool_name=tool_name,
    )
    return bugs
