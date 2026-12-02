"""
Pydantic Schemas for Static Code Analysis and Bug Reporting.
Defines response models for analysis summaries, severity distributions, and individual code issues.
"""
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class BugResponse(BaseModel):
    """Schema representing an individual detected code defect or security issue."""
    id: int = Field(..., description="Unique bug identifier")
    analysis_id: int = Field(..., description="Associated analysis run identifier")
    file_path: str = Field(..., description="Relative file path within project")
    line_number: Optional[int] = Field(None, description="Source code line number (1-indexed)")
    column_number: Optional[int] = Field(None, description="Source code column number (1-indexed)")
    issue_type: str = Field(..., description="Issue category: syntax_error, undefined_name, security_issue, etc.")
    severity: str = Field(..., description="Severity classification: Critical, High, Medium, Low")
    title: str = Field(..., description="Short descriptive title of the issue")
    description: str = Field(..., description="Detailed issue description and explanation")
    tool_name: str = Field(..., description="Originating analysis tool: ast, ruff, bandit")
    code_snippet: Optional[str] = Field(None, description="Source code context around the issue")
    created_at: datetime = Field(..., description="Creation timestamp (UTC)")

    model_config = ConfigDict(from_attributes=True)


class AnalysisResponse(BaseModel):
    """Schema representing the summary and metrics of an analysis run."""
    id: int = Field(..., description="Unique analysis run identifier")
    project_id: int = Field(..., description="Target project identifier")
    upload_id: int = Field(..., description="Target upload identifier")
    status: str = Field(..., description="Analysis status: pending, in_progress, completed, failed")
    total_files: int = Field(..., description="Total number of Python files analyzed")
    total_issues: int = Field(..., description="Total number of issues detected")
    critical_count: int = Field(..., description="Number of Critical issues")
    high_count: int = Field(..., description="Number of High severity issues")
    medium_count: int = Field(..., description="Number of Medium severity issues")
    low_count: int = Field(..., description="Number of Low severity issues")
    started_at: datetime = Field(..., description="Analysis start timestamp (UTC)")
    completed_at: Optional[datetime] = Field(None, description="Analysis completion timestamp (UTC)")

    model_config = ConfigDict(from_attributes=True)


class AnalysisWithBugsResponse(AnalysisResponse):
    """Extended schema including the complete list of detected bugs."""
    bugs: List[BugResponse] = Field(default_factory=list, description="List of detected bugs")
