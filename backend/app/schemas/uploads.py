"""
Pydantic Schemas for File Uploads and Extracted Project Files.
Defines response models for upload records, file items, and upload status.
"""
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class UploadResponse(BaseModel):
    """Response schema representing an upload record."""
    id: int = Field(..., description="Unique upload identifier")
    project_id: int = Field(..., description="ID of the associated project")
    original_filename: str = Field(..., description="Original name of the uploaded archive")
    file_size: int = Field(..., description="Archive size in bytes")
    upload_status: str = Field(..., description="Status of the upload: uploaded, extracted, or failed")
    uploaded_at: datetime = Field(..., description="Timestamp when the file was uploaded (UTC)")

    model_config = ConfigDict(from_attributes=True)


class FileItemResponse(BaseModel):
    """Schema representing an individual extracted project file."""
    path: str = Field(..., description="Relative file path within the project (using forward slashes)")
    size: int = Field(..., description="File size in bytes")


class UploadSuccessResponse(BaseModel):
    """Response returned upon successful ZIP upload and extraction."""
    message: str = Field(..., description="Operation status message")
    upload: UploadResponse = Field(..., description="Created upload record")
    detected_language: Optional[str] = Field(None, description="Automatically detected programming language")
    extracted_files_count: int = Field(..., description="Total number of successfully extracted files")
