"""
Projects API Router for FIXORA.
Provides CRUD endpoints for user project management with ownership enforcement,
search filtering, and JWT Bearer authentication.
"""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import User
from app.schemas.projects import (
    ProjectCreate,
    ProjectMessageResponse,
    ProjectResponse,
    ProjectUpdate,
)
from app.security.authentication import get_current_user
from app.services.project_service import ProjectService

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
@router.post(
    "/",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create New Project",
    responses={
        201: {"description": "Project successfully created and linked to authenticated user"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        422: {"description": "Validation error in request body"},
    },
)
def create_project(
    payload: ProjectCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    """
    Create a new project workspace:
    - Requires JWT Bearer authentication
    - Automatically links project to the authenticated user
    - Validates name, description, and programming language
    - Saves in SQLite database and returns created project
    """
    project = ProjectService.create_project(
        db=db,
        user_id=current_user.id,
        project_in=payload,
    )
    return project


@router.get(
    "",
    response_model=List[ProjectResponse],
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
@router.get(
    "/",
    response_model=List[ProjectResponse],
    status_code=status.HTTP_200_OK,
    summary="List Authenticated User Projects",
    responses={
        200: {"description": "List of projects owned by the authenticated user"},
        401: {"description": "Missing, invalid, or expired authentication token"},
    },
)
def list_projects(
    search: Optional[str] = Query(
        None,
        description="Optional filter to search projects by name (case-insensitive)"
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ProjectResponse]:
    """
    Retrieve all projects belonging exclusively to the authenticated user.
    - Does not expose other users' projects
    - Supports optional case-insensitive substring search by project name
    - Returns empty list if no matching projects exist
    """
    projects = ProjectService.get_user_projects(
        db=db,
        user_id=current_user.id,
        search=search,
    )
    return projects


@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    status_code=status.HTTP_200_OK,
    summary="Get Project Details by ID",
    responses={
        200: {"description": "Project details returned successfully"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
def get_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    """
    Fetch details of a single project by ID.
    - Requires JWT Bearer authentication
    - Enforces ownership verification
    - Returns 404 if project does not exist or belongs to another user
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
    return project


@router.put(
    "/{project_id}",
    response_model=ProjectResponse,
    status_code=status.HTTP_200_OK,
    summary="Update Project Details",
    responses={
        200: {"description": "Project successfully updated"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
        422: {"description": "Validation error in update fields"},
    },
)
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectResponse:
    """
    Update project details:
    - Allows updating name, description, programming_language, and status
    - Enforces ownership verification (returns 404 if not found or unowned)
    - Automatically updates the updated_at timestamp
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

    updated_project = ProjectService.update_project(
        db=db,
        project=project,
        project_in=payload,
    )
    return updated_project


@router.delete(
    "/{project_id}",
    response_model=ProjectMessageResponse,
    status_code=status.HTTP_200_OK,
    summary="Delete Project",
    responses={
        200: {"description": "Project successfully deleted"},
        401: {"description": "Missing, invalid, or expired authentication token"},
        404: {"description": "Project not found or not owned by user"},
    },
)
def delete_project(
    project_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectMessageResponse:
    """
    Delete a project:
    - Enforces ownership verification (returns 404 if not found or unowned)
    - Deletes only the authenticated user's project
    - Returns success response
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

    ProjectService.delete_project(db=db, project=project)
    return ProjectMessageResponse(
        message="Project deleted successfully",
        id=project_id,
    )
