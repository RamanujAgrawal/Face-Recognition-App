import asyncio
import logging
import shutil
import time
from pathlib import Path

from app import database
from app.config import settings

logger = logging.getLogger(__name__)


def get_job_dir(job_id: str) -> Path:
    return settings.temp_dir / job_id


def get_current_dir(job_id: str) -> Path:
    return get_job_dir(job_id) / "current"


def get_matches_dir(job_id: str) -> Path:
    return get_job_dir(job_id) / "matches"


def ensure_job_dirs(job_id: str) -> tuple[Path, Path]:
    current_dir = get_current_dir(job_id)
    matches_dir = get_matches_dir(job_id)
    current_dir.mkdir(parents=True, exist_ok=True)
    matches_dir.mkdir(parents=True, exist_ok=True)
    return current_dir, matches_dir


def get_disk_usage_percent(target_dir: Path | None = None) -> float:
    path = target_dir or settings.temp_dir
    path.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(path)
    if usage.total <= 0:
        return 0.0
    return (usage.used / usage.total) * 100.0


def has_disk_headroom(max_percent: int | None = None) -> bool:
    limit = max_percent if max_percent is not None else settings.disk_usage_max_percent
    return get_disk_usage_percent(settings.temp_dir) < limit


def purge_job_files(job_id: str, mark_cleared: bool = True) -> None:
    job_dir = get_job_dir(job_id)
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    if mark_cleared:
        database.update_job(job_id, session_cleared=1)


def purge_job_completely(job_id: str) -> bool:
    purge_job_files(job_id, mark_cleared=False)
    return database.delete_job_record(job_id)


async def periodic_cleanup_loop(stop_event: asyncio.Event, interval_seconds: int = 300) -> None:
    """Periodically purges expired job directories and database records."""
    while not stop_event.is_set():
        try:
            expired_ids = database.list_expired_job_ids(time.time())
            for job_id in expired_ids:
                purge_job_completely(job_id)
                logger.info("Expired session cleaned up: %s", job_id)
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.warning("Cleanup loop error: %s", exc)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
