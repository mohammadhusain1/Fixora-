"""
Safe Code Patching and Workspace Isolation Service for FIXORA.
Applies approved AI-generated code corrections to an isolated workspace copy of the project.
Preserves original uploaded files intact, prevents directory traversal and symlink attacks,
enforces atomic writes, detects code conflicts and ambiguous patch contexts,
and records an immutable audit history in the database.
"""
from datetime import datetime, timezone
import hashlib
import logging
import os
from pathlib import Path
import shutil
from typing import List, Optional
import uuid

from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import AIFixSuggestion, AppliedFix, Upload

logger = logging.getLogger("fixora.services.patch")


class PatchError(Exception):
    """Base exception for code patching failures."""
    pass


class TargetFileNotFoundError(PatchError):
    """Raised when the target file does not exist in the project workspace."""
    pass


class PatchConflictError(PatchError):
    """Raised when target file content has changed or does not match expected snippet."""
    pass


class PatchAmbiguousError(PatchError):
    """Raised when snippet matches multiple locations and line context cannot be resolved."""
    pass


class PatchSecurityError(PatchError):
    """Raised when path traversal, absolute path, or symlink violations are detected."""
    pass


class PatchService:
    """
    Service responsible for workspace isolation, safe code replacement,
    atomic writes, and patch application audit trails.
    """

    @staticmethod
    def get_workspace_dir(project_id: int, upload_id: int) -> Path:
        """Resolve workspace directory path for a project upload."""
        base_dir = Path(settings.STORAGE_DIR).resolve()
        return base_dir / "workspaces" / f"proj_{project_id}_{upload_id}"

    @staticmethod
    def ensure_workspace(project_id: int, upload: Upload) -> Path:
        """
        Ensure an isolated workspace copy exists for this upload.
        Copies the original extracted files to the workspace directory if not already created.
        Never modifies the original extracted files in storage/extracted.
        """
        workspace_dir = PatchService.get_workspace_dir(project_id, upload.id)
        if not workspace_dir.exists():
            if not upload.extracted_path:
                raise TargetFileNotFoundError("Upload has no extracted path recorded.")

            extracted_dir = Path(upload.extracted_path).resolve()
            if not extracted_dir.exists() or not extracted_dir.is_dir():
                raise TargetFileNotFoundError(f"Original extracted path does not exist on disk: {extracted_dir}")

            # Safely copy original extracted source files into the isolated workspace directory
            workspace_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(extracted_dir, workspace_dir, symlinks=False)
            logger.info("Initialized isolated workspace for project %s at %s", project_id, workspace_dir)

        return workspace_dir

    @staticmethod
    def validate_safe_path(workspace_dir: Path, rel_path: str) -> Path:
        """
        Validate that rel_path is strictly confined within workspace_dir:
        - Rejects empty paths
        - Rejects absolute paths
        - Rejects '..' traversal components
        - Rejects symlinks on target or any intermediate parent directory
        - Asserts resolved path is relative to workspace_dir
        """
        if not rel_path or not rel_path.strip():
            raise PatchSecurityError("Target file path is empty.")

        path_obj = Path(rel_path)
        if path_obj.is_absolute():
            raise PatchSecurityError(f"Absolute file paths are forbidden: '{rel_path}'")

        if ".." in path_obj.parts:
            raise PatchSecurityError(f"Path traversal sequence '..' detected in '{rel_path}'")

        resolved_workspace = workspace_dir.resolve()
        target_path = (workspace_dir / path_obj).resolve()

        if not target_path.is_relative_to(resolved_workspace):
            raise PatchSecurityError(f"Target path '{rel_path}' resolves outside workspace boundary.")

        # Check for symlink at target
        if target_path.is_symlink():
            raise PatchSecurityError(f"Symlinks are forbidden: '{rel_path}'")

        # Check all parent directories within the workspace boundary for symlinks
        curr = target_path.parent
        while curr != resolved_workspace and curr.is_relative_to(resolved_workspace):
            if curr.is_symlink():
                raise PatchSecurityError(f"Symlink directory component detected in path: '{rel_path}'")
            curr = curr.parent

        return target_path

    @staticmethod
    def apply_patch(
        db: Session,
        suggestion: AIFixSuggestion,
        user_id: int,
    ) -> AppliedFix:
        """
        Safely apply an approved AI fix suggestion to the isolated project workspace:
        1. Enforces status lifecycle: only 'approved' suggestions may be applied.
        2. Ensures isolated workspace directory exists without touching original extraction.
        3. Validates path traversal and symlink security.
        4. Validates target file existence and computes original content hash.
        5. Locates original code snippet; detects conflicts if file changed.
        6. Verifies unambiguous replacement context; rejects ambiguous matches.
        7. Performs atomic file write via temporary file replacement.
        8. Records AppliedFix history and updates suggestion status.
        """
        # Validate suggestion review status
        if suggestion.status == "applied":
            raise PatchError("Suggestion has already been applied.")
        if suggestion.status == "rejected":
            raise PatchError("Rejected suggestions cannot be applied.")
        if suggestion.status == "pending_review":
            raise PatchError("Suggestion must be approved before application.")
        if suggestion.status != "approved":
            raise PatchError(f"Only approved suggestions may be applied (current status: '{suggestion.status}').")

        # Validate replacement code presence
        if not suggestion.corrected_code or not suggestion.corrected_code.strip():
            raise PatchError("Suggestion contains no corrected replacement code to apply.")

        bug = suggestion.bug
        if not bug or not bug.analysis:
            raise PatchError("Suggestion is not associated with a valid bug or analysis.")

        analysis = bug.analysis
        project = analysis.project
        upload = analysis.upload

        if not project or not upload:
            raise PatchError("Associated project or upload not found.")

        # Step 1: Ensure workspace copy exists and validate target file path
        try:
            workspace_dir = PatchService.ensure_workspace(project.id, upload)
            target_path = PatchService.validate_safe_path(workspace_dir, bug.file_path)
            if not target_path.is_file():
                raise TargetFileNotFoundError(f"Target file '{bug.file_path}' does not exist in workspace.")
        except Exception as exc:
            return PatchService._record_failure(
                db=db,
                suggestion=suggestion,
                project_id=project.id,
                target_file=bug.file_path,
                error_message=str(exc),
                user_id=user_id,
                exception_to_raise=exc if isinstance(exc, PatchError) else PatchError(str(exc)),
            )

        # Step 2: Read current content and calculate original hash
        try:
            current_content = target_path.read_text(encoding="utf-8")
        except Exception as exc:
            return PatchService._record_failure(
                db=db,
                suggestion=suggestion,
                project_id=project.id,
                target_file=bug.file_path,
                error_message=f"Failed to read target file '{bug.file_path}': {exc}",
                user_id=user_id,
                exception_to_raise=PatchError(f"Failed to read target file: {exc}"),
            )

        original_hash = hashlib.sha256(current_content.encode("utf-8")).hexdigest()

        # Step 3: Validate code snippet context
        raw_snippet = bug.code_snippet
        if not raw_snippet or not raw_snippet.strip():
            return PatchService._record_failure(
                db=db,
                suggestion=suggestion,
                project_id=project.id,
                target_file=bug.file_path,
                error_message="Bug record does not contain an original code snippet to locate replacement target.",
                user_id=user_id,
                original_hash=original_hash,
                exception_to_raise=PatchConflictError("Missing code snippet context in bug record."),
            )

        clean_snippet = raw_snippet.strip()
        replacement = suggestion.corrected_code.strip()

        # Check if the snippet exists in the current file
        if clean_snippet not in current_content:
            return PatchService._record_failure(
                db=db,
                suggestion=suggestion,
                project_id=project.id,
                target_file=bug.file_path,
                error_message=(
                    f"Target file content has changed since analysis. "
                    f"Expected code snippet not found in '{bug.file_path}'."
                ),
                user_id=user_id,
                original_hash=original_hash,
                exception_to_raise=PatchConflictError(
                    f"Target file content has changed since analysis; expected snippet not found in '{bug.file_path}'."
                ),
            )

        # Step 4: Check for unambiguous placement
        occurrences = current_content.count(clean_snippet)
        if occurrences == 1:
            # Unambiguous single occurrence
            patched_content = current_content.replace(clean_snippet, replacement, 1)
        else:
            # Multiple occurrences: attempt to disambiguate by line number
            line_no = bug.line_number
            lines = current_content.splitlines(keepends=True)
            if line_no and 1 <= line_no <= len(lines) and clean_snippet in lines[line_no - 1]:
                target_line = lines[line_no - 1]
                new_line = target_line.replace(clean_snippet, replacement, 1)
                lines[line_no - 1] = new_line
                patched_content = "".join(lines)
            else:
                return PatchService._record_failure(
                    db=db,
                    suggestion=suggestion,
                    project_id=project.id,
                    target_file=bug.file_path,
                    error_message=(
                        f"Patch context is ambiguous: code snippet appears {occurrences} times in '{bug.file_path}' "
                        f"and line context cannot uniquely identify the target line."
                    ),
                    user_id=user_id,
                    original_hash=original_hash,
                    exception_to_raise=PatchAmbiguousError(
                        f"Ambiguous patch context: snippet matches {occurrences} locations in '{bug.file_path}'."
                    ),
                )

        # Step 5: Atomic file write to avoid file corruption
        temp_file = target_path.with_name(f".{target_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(temp_file, "w", encoding="utf-8", newline="") as f:
                f.write(patched_content)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_file, target_path)
        except Exception as exc:
            if temp_file.exists():
                temp_file.unlink(missing_ok=True)
            return PatchService._record_failure(
                db=db,
                suggestion=suggestion,
                project_id=project.id,
                target_file=bug.file_path,
                error_message=f"Atomic write to '{bug.file_path}' failed: {exc}",
                user_id=user_id,
                original_hash=original_hash,
                exception_to_raise=PatchError(f"Atomic file write failed: {exc}"),
            )

        # Step 6: Record successful application and audit record
        patched_hash = hashlib.sha256(patched_content.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)

        suggestion.status = "applied"
        suggestion.applied_at = now
        suggestion.updated_at = now

        applied_fix = AppliedFix(
            project_id=project.id,
            suggestion_id=suggestion.id,
            target_file=bug.file_path,
            original_content_hash=original_hash,
            patched_content_hash=patched_hash,
            status="applied",
            applied_by=user_id,
            applied_at=now,
            error_message=None,
        )
        db.add(applied_fix)
        db.commit()
        db.refresh(applied_fix)
        db.refresh(suggestion)

        logger.info(
            "Successfully applied fix suggestion id=%s to workspace file '%s' (hash: %s -> %s)",
            suggestion.id,
            bug.file_path,
            original_hash[:8],
            patched_hash[:8],
        )
        return applied_fix

    @staticmethod
    def _record_failure(
        db: Session,
        suggestion: AIFixSuggestion,
        project_id: int,
        target_file: str,
        error_message: str,
        user_id: int,
        original_hash: str = "unknown",
        exception_to_raise: Exception = PatchError("Patch application failed"),
    ) -> None:
        """
        Record a failed patch application attempt in the database audit log,
        update suggestion status to 'apply_failed', and re-raise the specific exception.
        """
        now = datetime.now(timezone.utc)
        suggestion.status = "apply_failed"
        suggestion.updated_at = now

        failed_fix = AppliedFix(
            project_id=project_id,
            suggestion_id=suggestion.id,
            target_file=target_file,
            original_content_hash=original_hash,
            patched_content_hash=None,
            status="failed",
            applied_by=user_id,
            applied_at=now,
            error_message=error_message,
        )
        db.add(failed_fix)
        db.commit()
        db.refresh(suggestion)

        logger.warning(
            "Fix application failed for suggestion id=%s on '%s': %s",
            suggestion.id,
            target_file,
            error_message,
        )
        raise exception_to_raise

    @staticmethod
    def get_applied_fixes_for_project(db: Session, project_id: int) -> List[AppliedFix]:
        """Fetch change history and applied fixes for a project ordered by applied timestamp."""
        return (
            db.query(AppliedFix)
            .filter(AppliedFix.project_id == project_id)
            .order_by(AppliedFix.applied_at.desc())
            .all()
        )
