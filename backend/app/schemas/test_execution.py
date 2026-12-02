"""
Pydantic Schemas for Docker Sandbox Execution & Verification (Step 8).
Defines request payloads, test execution details, verification reports, and paginated history.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field


class TestPlanResponse(BaseModel):
    """Schema representing detected test configuration and command plan."""
    __test__ = False
    detected_language: str = Field(..., description="Detected programming language: python, javascript, java, unknown")
    detected_framework: str = Field(..., description="Detected test framework: pytest, unittest, npm-test, junit, none, unsupported")
    test_files: List[str] = Field(default_factory=list, description="Relative paths to discovered test files")
    command_identifier: str = Field(..., description="High-level test command identifier (e.g. pytest, unittest, npm-test)")
    predefined_command: List[str] = Field(default_factory=list, description="Predefined safe command arguments")
    dependency_status: str = Field("unknown", description="Dependency readiness status: available, missing, unknown")
    status: str = Field(..., description="Plan status: ready, no_tests_detected, unsupported_language, missing_dependencies")
    message: str = Field(..., description="Explanation of test detection findings")

    model_config = ConfigDict(from_attributes=True)


class TestRunRequest(BaseModel):
    """Request payload for initiating a test execution run."""
    __test__ = False
    target: str = Field(
        "working_copy",
        description="Target workspace for execution: 'working_copy' (default) or 'baseline'",
    )
    suggestion_id: Optional[int] = Field(
        None,
        description="Optional applied suggestion ID to execute comparative fix verification (baseline vs patched)",
    )


class TestExecutionResponse(BaseModel):
    """Schema representing a single test execution record."""
    __test__ = False
    execution_id: str = Field(..., description="Unique UUID for this execution run")
    project_id: int = Field(..., description="Associated project identifier")
    associated_suggestion_id: Optional[int] = Field(None, description="Referenced AI fix suggestion ID if applicable")
    baseline_execution_id: Optional[str] = Field(None, description="UUID of associated baseline run if applicable")
    execution_type: str = Field(..., description="Type of run: baseline, patched, verification")
    detected_language: str = Field(..., description="Language identified: python, javascript, java, unknown")
    test_framework: str = Field(..., description="Framework: pytest, unittest, npm-test, junit, unknown")
    test_command_identifier: str = Field(..., description="Command label executed")
    execution_status: str = Field(..., description="Status: queued, running, completed, failed, timed_out, blocked")
    test_result: str = Field(..., description="Outcome: PASS, FAIL, IMPROVED, REGRESSED, UNCHANGED, INCONCLUSIVE, BLOCKED")
    tests_total: int = Field(0, description="Total count of discovered test cases")
    tests_passed: int = Field(0, description="Count of passing tests")
    tests_failed: int = Field(0, description="Count of failing tests")
    tests_skipped: int = Field(0, description="Count of skipped tests")
    exit_code: Optional[int] = Field(None, description="Process exit status code")
    stdout: Optional[str] = Field(None, description="Truncated standard output (max 1 MB)")
    stderr: Optional[str] = Field(None, description="Truncated standard error (max 1 MB)")
    duration_ms: int = Field(0, description="Execution duration in milliseconds")
    timed_out: bool = Field(False, description="Whether execution timed out")
    resource_limit_events: Optional[str] = Field(None, description="Memory, CPU, or process throttling alerts")
    comparison_summary: Optional[str] = Field(None, description="Summary comparison for verification runs")
    error_message: Optional[str] = Field(None, description="Diagnostic error details if execution failed")
    started_at: datetime = Field(..., description="Execution start timestamp (UTC)")
    completed_at: Optional[datetime] = Field(None, description="Execution completion timestamp (UTC)")

    model_config = ConfigDict(from_attributes=True)


class VerificationReportResponse(BaseModel):
    """Schema representing a comparative verification report (Baseline vs Patched)."""
    project_id: int = Field(..., description="Project identifier")
    suggestion_id: int = Field(..., description="Verified AI fix suggestion ID")
    test_result: str = Field(..., description="Comparison verdict: IMPROVED, REGRESSED, UNCHANGED, PASS, FAIL, INCONCLUSIVE, BLOCKED")
    summary: str = Field(..., description="Human-readable summary of comparative test behavior")
    baseline: TestExecutionResponse = Field(..., description="Baseline test execution result")
    patched: TestExecutionResponse = Field(..., description="Patched working-copy test execution result")
    metrics: Dict[str, Any] = Field(default_factory=dict, description="Numerical comparison deltas")


class PaginatedTestRunsResponse(BaseModel):
    """Paginated list of execution history records."""
    total: int = Field(..., description="Total available test run records")
    page: int = Field(..., description="Current page number (1-indexed)")
    page_size: int = Field(..., description="Number of items per page")
    items: List[TestExecutionResponse] = Field(default_factory=list, description="List of test execution summaries")
