"""
Pydantic Schemas for Project Management.
Defines request payloads and response models for project creation,
updates, retrieval, and deletion operations.
"""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProjectBase(BaseModel):
    """Base schema for common project attributes."""
    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Project name",
        examples=["E-Commerce API"]
    )
    description: Optional[str] = Field(
        None,
        max_length=1000,
        description="Optional project description",
        examples=["Web debugging and root-cause analysis workspace"]
    )
    programming_language: str = Field(
        "Python",
        min_length=1,
        max_length=50,
        description="Primary programming language (defaults to Python)",
        examples=["Python"]
    )

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Project name cannot be empty or whitespace only")
        return cleaned

    @field_validator("programming_language")
    @classmethod
    def validate_programming_language(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            return "Python"
        return cleaned


class ProjectCreate(ProjectBase):
    """Request payload for creating a new project."""
    pass


class ProjectUpdate(BaseModel):
    """Request payload for updating an existing project."""
    name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=100,
        description="Updated project name",
        examples=["Updated API Service"]
    )
    description: Optional[str] = Field(
        None,
        max_length=1000,
        description="Updated project description",
        examples=["Refactored backend service"]
    )
    programming_language: Optional[str] = Field(
        None,
        min_length=1,
        max_length=50,
        description="Updated programming language",
        examples=["TypeScript"]
    )
    status: Optional[str] = Field(
        None,
        min_length=1,
        max_length=50,
        description="Updated project status (e.g. active, archived, completed)",
        examples=["active"]
    )

    @field_validator("name")
    @classmethod
    def validate_update_name(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Project name cannot be empty or whitespace only")
            return cleaned
        return v

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: Optional[str]) -> Optional[str]:
        if v is not None:
            cleaned = v.strip().lower()
            if not cleaned:
                raise ValueError("Status cannot be empty or whitespace only")
            return cleaned
        return v


class ProjectResponse(BaseModel):
    """Response schema returning sanitized project details."""
    id: int = Field(..., description="Unique primary key project identifier")
    name: str = Field(..., description="Project name")
    description: Optional[str] = Field(None, description="Project description")
    programming_language: str = Field(..., description="Primary programming language")
    status: str = Field(..., description="Project status")
    user_id: int = Field(..., description="User ID of the project owner")
    created_at: datetime = Field(..., description="Project creation timestamp (UTC)")
    updated_at: datetime = Field(..., description="Project last modified timestamp (UTC)")

    model_config = ConfigDict(from_attributes=True)


class ProjectMessageResponse(BaseModel):
    """Standard message response schema for operations like delete."""
    message: str = Field(..., description="Operation status message")
    id: int = Field(..., description="Target project identifier")
