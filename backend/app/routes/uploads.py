"""
Uploads and Extracted Files Router for FIXORA.
Provides endpoints for:
- Uploading and securely extracting ZIP archives
- Listing extracted files with relative paths and sizes
- Retrieving upload version history for a project
"""
import logging
from typing import List

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import User
from app.schemas.uploads import (
    FileItemResponse,
    UploadResponse,
    UploadSuccessResponse,
)
from app.security.authentication import get_current_user
from app.services.project_service import ProjectService
from app.services.upload_service import UploadService, UploadValidationError

logger = logging.getLogger("fixora.routes.uploads")

router = APIRouter(prefix="/projects", tags=["Uploads"])


@router.post(
    "/{project_id}/upload",
    response_model=UploadSuccessResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and Extract Project ZIP Archive",
    responses={
        201: {"description": "ZIP archive uploaded and securely extracted"},
        400: {"description": "Invalid archive, security policy violation, or exceeded size limits"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
async def upload_project_zip(
    project_id: int,
    file: UploadFile = File(..., description="ZIP archive containing project source files (max 50 MB)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UploadSuccessResponse:
    """
    Upload and securely extract a ZIP archive for a specified project:
    - Enforces project ownership
    - Validates file type (.zip only) and archive integrity
    - Limits archive upload size to 50 MB
    - Protects against ZIP Slip, path traversal, symlinks, and ZIP bombs
    - Limits extraction to 200 MB and 2,000 files
    - Cleans up partial files upon any extraction failure
    - Automatically detects project technology stack (Python, JavaScript, Java)
    - Records upload metadata in SQLite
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

    try:
        upload_record, detected_language, file_count = await UploadService.process_zip_upload(
            db=db,
            project=project,
            file=file,
        )
        return UploadSuccessResponse(
            message="ZIP archive uploaded and securely extracted successfully",
            upload=UploadResponse.model_validate(upload_record),
            detected_language=detected_language,
            extracted_files_count=file_count,
        )
    except UploadValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )


@router.get(
    "/{project_id}/files",
    response_model=List[FileItemResponse],
    status_code=status.HTTP_200_OK,
    summary="List Extracted Project Files",
    responses={
        200: {"description": "List of extracted files with relative paths and sizes"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
def list_project_files(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[FileItemResponse]:
    """
    Retrieve relative file paths and sizes of extracted project source files:
    - Enforces project ownership
    - Exposes only relative paths (e.g. 'src/main.py')
    - Never exposes absolute server filesystem paths
    - Returns empty list if project has no extracted files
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

    files = UploadService.get_extracted_files(db=db, project_id=project_id)
    return files


@router.get(
    "/{project_id}/uploads",
    response_model=List[UploadResponse],
    status_code=status.HTTP_200_OK,
    summary="Get Project Upload History",
    responses={
        200: {"description": "Historical list of project archive uploads"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
def get_upload_history(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[UploadResponse]:
    """
    Retrieve upload history for a project:
    - Enforces project ownership
    - Returns original filename, file size, status, and upload timestamp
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

    uploads = UploadService.get_project_uploads(db=db, project_id=project_id)
    return [UploadResponse.model_validate(u) for u in uploads]
