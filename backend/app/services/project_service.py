"""
Project Service Module.
Encapsulates business logic, database queries, and data manipulation
for project management.
"""
from datetime import datetime, timezone
import logging
from typing import List, Optional

from sqlalchemy.orm import Session

from app.database.models import Project
from app.schemas.projects import ProjectCreate, ProjectUpdate

logger = logging.getLogger("fixora.services.project")


class ProjectService:
    """Service handling CRUD operations and queries for User Projects."""

    @staticmethod
    def create_project(db: Session, user_id: int, project_in: ProjectCreate) -> Project:
        """
        Create a new project associated with the given user.
        """
        now = datetime.now(timezone.utc)
        project = Project(
            name=project_in.name,
            description=project_in.description,
            programming_language=project_in.programming_language,
            status="active",
            user_id=user_id,
            created_at=now,
            updated_at=now,
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        logger.info("Created project id=%s for user_id=%s", project.id, user_id)
        return project

    @staticmethod
    def get_user_projects(
        db: Session,
        user_id: int,
        search: Optional[str] = None
    ) -> List[Project]:
        """
        Retrieve all projects belonging to the specified user.
        Supports case-insensitive search by project name.
        """
        query = db.query(Project).filter(Project.user_id == user_id)
        if search:
            cleaned_search = search.strip()
            if cleaned_search:
                query = query.filter(Project.name.ilike(f"%{cleaned_search}%"))
        return query.order_by(Project.created_at.desc()).all()

    @staticmethod
    def get_project_by_id(
        db: Session,
        project_id: int,
        user_id: int
    ) -> Optional[Project]:
        """
        Fetch a project by ID ensuring it belongs to the given user.
        Returns None if not found or owned by a different user.
        """
        return db.query(Project).filter(
            Project.id == project_id,
            Project.user_id == user_id
        ).first()

    @staticmethod
    def update_project(
        db: Session,
        project: Project,
        project_in: ProjectUpdate
    ) -> Project:
        """
        Update project details and automatically update updated_at timestamp.
        """
        update_data = project_in.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(project, field, value)

        project.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(project)
        logger.info("Updated project id=%s", project.id)
        return project

    @staticmethod
    def delete_project(db: Session, project: Project) -> None:
        """
        Delete a project record from the database.
        """
        project_id = project.id
        db.delete(project)
        db.commit()
        logger.info("Deleted project id=%s", project_id)
