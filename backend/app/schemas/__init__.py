"""
API schemas package.
"""
from app.schemas.ai_review import (
    AIFixOutputSchema,
    AIFixSuggestionResponse,
    AIReviewSummaryResponse,
    AppliedFixResponse,
    ApplyFixResultResponse,
    FixReviewActionResponse,
    RejectSuggestionRequest,
)
from app.schemas.analysis import (
    AnalysisResponse,
    AnalysisWithBugsResponse,
    BugResponse,
)
from app.schemas.auth import (
    TokenResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
)
from app.schemas.projects import (
    ProjectCreate,
    ProjectMessageResponse,
    ProjectResponse,
    ProjectUpdate,
)
from app.schemas.test_execution import (
    PaginatedTestRunsResponse,
    TestExecutionResponse,
    TestPlanResponse,
    TestRunRequest,
    VerificationReportResponse,
)
from app.schemas.uploads import (
    FileItemResponse,
    UploadResponse,
    UploadSuccessResponse,
)

__all__ = [
    "TokenResponse",
    "UserLoginRequest",
    "UserRegisterRequest",
    "UserResponse",
    "ProjectCreate",
    "ProjectUpdate",
    "ProjectResponse",
    "ProjectMessageResponse",
    "UploadResponse",
    "FileItemResponse",
    "UploadSuccessResponse",
    "BugResponse",
    "AnalysisResponse",
    "AnalysisWithBugsResponse",
    "AIFixOutputSchema",
    "AIFixSuggestionResponse",
    "AIReviewSummaryResponse",
    "RejectSuggestionRequest",
    "FixReviewActionResponse",
    "AppliedFixResponse",
    "ApplyFixResultResponse",
    "TestPlanResponse",
    "TestRunRequest",
    "TestExecutionResponse",
    "VerificationReportResponse",
    "PaginatedTestRunsResponse",
]
