"""
Upload Service for FIXORA.
Orchestrates file upload validation, unique storage allocation,
secure extraction, database recording, file listing, and project metadata updates.
"""
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import shutil
from typing import List, Optional, Tuple
import uuid

from fastapi import UploadFile
from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import Project, Upload
from app.schemas.uploads import FileItemResponse
from app.services.extraction_service import ExtractionService, SecureExtractionError
from app.services.project_detection_service import ProjectDetectionService

logger = logging.getLogger("fixora.services.upload")


class UploadValidationError(Exception):
    """Raised when an uploaded file fails validation or size limits."""
    pass


class UploadService:
    """Service handling file upload streaming, metadata persistence, and file queries."""

    @staticmethod
    def get_storage_paths() -> Tuple[Path, Path]:
        """Resolve base storage directories for uploads and extracted files."""
        base_dir = Path(settings.STORAGE_DIR).resolve()
        uploads_dir = base_dir / "uploads"
        extracted_base_dir = base_dir / "extracted"

        uploads_dir.mkdir(parents=True, exist_ok=True)
        extracted_base_dir.mkdir(parents=True, exist_ok=True)
        return uploads_dir, extracted_base_dir

    @staticmethod
    async def process_zip_upload(
        db: Session,
        project: Project,
        file: UploadFile,
    ) -> Tuple[Upload, Optional[str], int]:
        """
        Validate, store, and securely extract a ZIP archive:
        - Checks extension (.zip)
        - Enforces MAX_UPLOAD_SIZE_BYTES (50 MB) while streaming
        - Stores with unique UUID filename
        - Invokes ExtractionService with sandboxing
        - Updates project language upon detection
        - Records upload state in database
        """
        raw_filename = file.filename or "archive.zip"

        # Validate file extension
        if not raw_filename.lower().endswith(".zip"):
            raise UploadValidationError("Invalid file type. Only ZIP archives (.zip) are supported.")

        # Sanitize original filename (keep only basename)
        sanitized_original = Path(raw_filename).name

        # Generate unique storage filename
        unique_id = uuid.uuid4().hex
        stored_filename = f"{unique_id}.zip"

        uploads_dir, extracted_base_dir = UploadService.get_storage_paths()
        target_zip_path = uploads_dir / stored_filename
        target_extract_dir = extracted_base_dir / f"proj_{project.id}_{unique_id}"

        # Stream upload to disk while enforcing max file size
        total_bytes = 0
        try:
            with open(target_zip_path, "wb") as dst:
                while chunk := await file.read(65536):
                    total_bytes += len(chunk)
                    if total_bytes > settings.MAX_UPLOAD_SIZE_BYTES:
                        raise UploadValidationError(
                            f"Uploaded file exceeds maximum limit of 50 MB ({total_bytes} bytes)"
                        )
                    dst.write(chunk)
        except Exception:
            # Clean up partial uploaded file on transfer failure
            if target_zip_path.exists():
                target_zip_path.unlink(missing_ok=True)
            raise

        # Check for empty file upload
        if total_bytes == 0:
            if target_zip_path.exists():
                target_zip_path.unlink(missing_ok=True)
            raise UploadValidationError("Uploaded file is empty (0 bytes)")

        # Record initial upload metadata
        now = datetime.now(timezone.utc)
        upload_record = Upload(
            project_id=project.id,
            original_filename=sanitized_original,
            stored_filename=stored_filename,
            file_size=total_bytes,
            upload_status="uploaded",
            extracted_path=None,
            uploaded_at=now,
        )
        db.add(upload_record)
        db.commit()
        db.refresh(upload_record)

        # Secure extraction
        detected_language: Optional[str] = None
        extracted_file_count = 0
        try:
            extracted_files = ExtractionService.extract_zip(
                zip_path=target_zip_path,
                destination_dir=target_extract_dir,
            )
            extracted_file_count = len(extracted_files)

            # Update upload status
            upload_record.upload_status = "extracted"
            upload_record.extracted_path = str(target_extract_dir)

            # Detect project language and update project if found
            detected_language = ProjectDetectionService.detect_language(target_extract_dir)
            if detected_language:
                project.programming_language = detected_language

            db.commit()
            db.refresh(upload_record)
            logger.info(
                "Upload %d processed successfully for project %d (%d files extracted)",
                upload_record.id,
                project.id,
                extracted_file_count,
            )
            return upload_record, detected_language, extracted_file_count

        except SecureExtractionError as exc:
            upload_record.upload_status = "failed"
            db.commit()
            logger.warning("Extraction failed for upload %d: %s", upload_record.id, exc)
            raise UploadValidationError(f"ZIP extraction rejected: {str(exc)}")
        except Exception as exc:
            upload_record.upload_status = "failed"
            db.commit()
            logger.error("Unexpected failure extracting upload %d: %s", upload_record.id, exc, exc_info=True)
            raise UploadValidationError(f"Archive extraction failed: {str(exc)}")

    @staticmethod
    def get_project_uploads(db: Session, project_id: int) -> List[Upload]:
        """Retrieve all upload records for a project in reverse chronological order."""
        return db.query(Upload).filter(
            Upload.project_id == project_id
        ).order_by(Upload.uploaded_at.desc()).all()

    @staticmethod
    def get_extracted_files(db: Session, project_id: int) -> List[FileItemResponse]:
        """
        List all relative file paths and sizes from the latest successful extraction.
        Never reveals absolute server paths.
        """
        latest_upload = db.query(Upload).filter(
            Upload.project_id == project_id,
            Upload.upload_status == "extracted"
        ).order_by(Upload.uploaded_at.desc()).first()

        if not latest_upload or not latest_upload.extracted_path:
            return []

        extract_root = Path(latest_upload.extracted_path)
        if not extract_root.exists() or not extract_root.is_dir():
            return []

        file_items: List[FileItemResponse] = []
        for root, _, files in os.walk(extract_root):
            for filename in files:
                full_file_path = Path(root) / filename
                try:
                    rel_path = full_file_path.relative_to(extract_root).as_posix()
                    size = full_file_path.stat().st_size
                    file_items.append(FileItemResponse(path=rel_path, size=size))
                except (ValueError, OSError):
                    continue

        # Sort files by relative path for consistent output
        file_items.sort(key=lambda item: item.path)
        return file_items
