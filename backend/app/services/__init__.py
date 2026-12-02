"""
Services package initialization.
"""
from app.services.ai.ai_service import AIService
from app.services.ai.base_provider import (
    AIProviderError,
    AIRateLimitError,
    AITimeoutError,
    BaseAIProvider,
)
from app.services.code_analysis.orchestrator import AnalysisService
from app.services.extraction_service import ExtractionService, SecureExtractionError
from app.services.project_detection_service import ProjectDetectionService
from app.services.project_service import ProjectService
from app.services.upload_service import UploadService, UploadValidationError

from app.services.patch_service import (
    PatchAmbiguousError,
    PatchConflictError,
    PatchError,
    PatchSecurityError,
    PatchService,
    TargetFileNotFoundError,
)
from app.services.docker import (
    ComparisonOutcome,
    ComparisonService,
    ConcurrencyLimitExceededError,
    DockerSandboxError,
    DockerSandboxService,
    DockerUnavailableError,
    ExecutionResult,
    ExecutionService,
    ImageNotFoundError,
    InvalidProjectStateError,
    TestDetectionService,
    TestPlan,
    TimeoutExecutionError,
    get_docker_client,
)

__all__ = [
    "ProjectService",
    "ExtractionService",
    "SecureExtractionError",
    "ProjectDetectionService",
    "UploadService",
    "UploadValidationError",
    "AnalysisService",
    "AIService",
    "BaseAIProvider",
    "AIProviderError",
    "AIRateLimitError",
    "AITimeoutError",
    "PatchService",
    "PatchError",
    "TargetFileNotFoundError",
    "PatchConflictError",
    "PatchAmbiguousError",
    "PatchSecurityError",
    "DockerSandboxService",
    "DockerSandboxError",
    "DockerUnavailableError",
    "ImageNotFoundError",
    "TimeoutExecutionError",
    "ExecutionResult",
    "get_docker_client",
    "TestDetectionService",
    "TestPlan",
    "ComparisonService",
    "ComparisonOutcome",
    "ExecutionService",
    "ConcurrencyLimitExceededError",
    "InvalidProjectStateError",
]
