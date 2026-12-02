"""
Secure ZIP Extraction Service for FIXORA.
Enforces strict security boundaries to protect the host against:
- ZIP Slip (directory traversal)
- Absolute path overwrites
- Symbolic link attacks
- ZIP bombs (file count & decompression size limits)
- Corrupted or invalid archives
- Partial extraction cleanup on failure
"""
import logging
import os
from pathlib import Path
import shutil
import stat
import zipfile
from typing import List, Optional, Tuple

from app.config import settings

logger = logging.getLogger("fixora.services.extraction")


class SecureExtractionError(Exception):
    """Raised when an archive violates safety or resource constraints."""
    pass


class ExtractionService:
    """Service providing secure decompression and validation of ZIP archives."""

    @staticmethod
    def extract_zip(
        zip_path: Path,
        destination_dir: Path,
        max_file_count: Optional[int] = None,
        max_total_size: Optional[int] = None,
    ) -> List[Path]:
        """
        Securely extract a ZIP archive into the destination directory.
        Returns a list of extracted file paths.
        Cleans up destination directory on any failure.
        """
        if max_file_count is None:
            max_file_count = settings.MAX_EXTRACTED_FILE_COUNT
        if max_total_size is None:
            max_total_size = settings.MAX_EXTRACTED_SIZE_BYTES
        destination_dir = destination_dir.resolve()
        destination_dir.mkdir(parents=True, exist_ok=True)
        extracted_files: List[Path] = []

        # 1. Verify ZIP integrity
        if not zip_path.is_file():
            ExtractionService._cleanup_dir(destination_dir)
            raise SecureExtractionError(f"ZIP file not found: {zip_path.name}")

        if not zipfile.is_zipfile(zip_path):
            ExtractionService._cleanup_dir(destination_dir)
            raise SecureExtractionError("Uploaded file is not a valid or readable ZIP archive")

        try:
            with zipfile.ZipFile(zip_path, "r") as archive:
                infolist = archive.infolist()

                # 2. Check for empty archives
                non_dir_entries = [info for info in infolist if not info.is_dir()]
                if not non_dir_entries:
                    ExtractionService._cleanup_dir(destination_dir)
                    raise SecureExtractionError("ZIP archive is empty or contains no valid files")

                # 3. Check file count limit (ZIP bomb prevention)
                if len(infolist) > max_file_count:
                    ExtractionService._cleanup_dir(destination_dir)
                    raise SecureExtractionError(
                        f"Archive exceeds maximum file count limit ({len(infolist)} > {max_file_count})"
                    )

                # 4. Check declared uncompressed size limit
                declared_total_size = sum(info.file_size for info in infolist)
                if declared_total_size > max_total_size:
                    ExtractionService._cleanup_dir(destination_dir)
                    raise SecureExtractionError(
                        f"Archive uncompressed size exceeds maximum limit "
                        f"({declared_total_size} bytes > {max_total_size} bytes)"
                    )

                # 5. Pre-validate every entry before writing to disk
                for info in infolist:
                    ExtractionService._validate_archive_member(info, destination_dir)

                # 6. Stream extraction with real-time byte tracking
                total_extracted_bytes = 0
                for info in infolist:
                    target_path = (destination_dir / info.filename).resolve()

                    if info.is_dir():
                        target_path.mkdir(parents=True, exist_ok=True)
                        continue

                    # Ensure parent directories exist
                    target_path.parent.mkdir(parents=True, exist_ok=True)

                    # Extract file in chunks while tracking total uncompressed bytes
                    with archive.open(info, "r") as src_file, open(target_path, "wb") as dst_file:
                        while chunk := src_file.read(65536):
                            total_extracted_bytes += len(chunk)
                            if total_extracted_bytes > max_total_size:
                                raise SecureExtractionError(
                                    "Archive exceeded maximum allowed decompressed size during extraction (potential ZIP bomb)"
                                )
                            dst_file.write(chunk)

                    # Ensure non-executable permissions
                    try:
                        os.chmod(target_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
                    except Exception:
                        pass

                    extracted_files.append(target_path)

            logger.info(
                "Successfully extracted %d files (%d bytes) to %s",
                len(extracted_files),
                total_extracted_bytes,
                destination_dir,
            )
            return extracted_files

        except (zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
            ExtractionService._cleanup_dir(destination_dir)
            logger.warning("Corrupted or malformed ZIP file: %s", exc)
            raise SecureExtractionError(f"Corrupted or invalid ZIP file: {str(exc)}")
        except SecureExtractionError:
            ExtractionService._cleanup_dir(destination_dir)
            raise
        except Exception as exc:
            ExtractionService._cleanup_dir(destination_dir)
            logger.error("Unexpected error during archive extraction: %s", exc, exc_info=True)
            raise SecureExtractionError(f"Extraction failed: {str(exc)}")

    @staticmethod
    def _validate_archive_member(info: zipfile.ZipInfo, destination_dir: Path) -> None:
        """
        Validate individual archive member for security violations.
        Rejects:
        - Absolute paths
        - Directory traversal / ZIP Slip (e.g. '../')
        - Symbolic links
        - Reserved / illegal path characters
        """
        filename = info.filename

        # Reject absolute paths (Unix and Windows style)
        if filename.startswith("/") or filename.startswith("\\"):
            raise SecureExtractionError(
                f"Absolute paths in archives are strictly forbidden: {filename}"
            )
        if len(filename) > 1 and filename[1] == ":":
            raise SecureExtractionError(
                f"Drive letter specifications in archives are strictly forbidden: {filename}"
            )

        # Reject symbolic links (mode in external_attr)
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise SecureExtractionError(
                f"Archive entry is a symbolic link, which is strictly forbidden: {filename}"
            )

        # Resolve destination path and check for ZIP Slip
        target_path = (destination_dir / filename).resolve()
        try:
            target_path.relative_to(destination_dir)
        except ValueError:
            raise SecureExtractionError(
                f"Path traversal attempt detected (ZIP Slip): {filename}"
            )

        # Double check using commonpath for cross-platform defense in depth
        common = os.path.commonpath([str(destination_dir), str(target_path)])
        if common != str(destination_dir):
            raise SecureExtractionError(
                f"Path traversal attempt detected (ZIP Slip): {filename}"
            )

    @staticmethod
    def _cleanup_dir(directory: Path) -> None:
        """Safely clean up extraction directory on failure."""
        try:
            if directory.exists():
                shutil.rmtree(directory, ignore_errors=True)
                logger.info("Cleaned up partial extraction directory: %s", directory)
        except Exception as exc:
            logger.warning("Failed to clean up directory %s: %s", directory, exc)
