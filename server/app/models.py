from typing import Literal, Optional
from pydantic import BaseModel, Field


class ApiError(Exception):
    """Structured API error mapped to a consistent JSON error envelope."""

    def __init__(self, status_code: int, code: str, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


class ErrorEnvelope(BaseModel):
    detail: str
    code: str


class HealthResponse(BaseModel):
    status: str
    model_loaded: bool
    model_pack: str
    api_key_configured: bool


class JobCreateResponse(BaseModel):
    job_id: str
    status: str
    auth_mode: Literal["oauth", "api_key"]
    reference_mode: Literal["photos", "video"]
    reference_samples_used: int
    folder_id: str
    folder_name: str


class MatchItem(BaseModel):
    photo_id: str
    file_id: str = ""
    filename: str
    original_name: str
    folder_path: str
    similarity: float
    faces_detected: int
    width: int
    height: int
    image_url: str
    thumb_url: str
    preview_url: str = ""


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    stage: str
    auth_mode: str
    reference_mode: str
    folder_id: str
    folder_name: str
    threshold: float
    discovered_files: int
    scanned_count: int
    total_count: int
    matched_count: int
    skipped_count: int
    message: str
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    session_cleared: bool = False
    created_at: float
    completed_at: Optional[float] = None
    expires_at: Optional[float] = None
    matches: list[MatchItem] = Field(default_factory=list)


class DownloadZipRequest(BaseModel):
    photo_ids: Optional[list[str]] = None


class DeleteJobResponse(BaseModel):
    deleted: bool
