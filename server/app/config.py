import os
import tempfile
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_temp_dir() -> Path:
    return Path(tempfile.gettempdir()) / "face_extractor"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_drive_api_key: str = ""
    cors_origins: str = "http://localhost:5173"
    temp_dir: Path = _default_temp_dir()
    db_path: Path | None = None
    session_ttl_seconds: int = 3600
    insightface_home: str = os.path.expanduser("~/.insightface")
    insightface_model: str = "buffalo_sc"
    det_size: int = 640
    max_image_edge: int = 1024
    match_max_edge: int = 2048
    thumb_max_edge: int = 360
    output_jpg_quality: int = 88
    max_ref_images: int = 5
    max_ref_video_mb: int = 15
    max_fallback_file_bytes: int = 25 * 1024 * 1024
    min_free_bytes: int = 35 * 1024 * 1024
    stale_session_max_age_seconds: int = 900
    sse_heartbeat_seconds: float = 3.0
    gc_interval_images: int = 25
    drive_page_size: int = 100

    @property
    def resolved_db_path(self) -> Path:
        return self.db_path if self.db_path is not None else self.temp_dir / "jobs.db"

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip().rstrip("/")
        ]
        return origins or ["http://localhost:5173"]


settings = Settings()
