import asyncio
import logging
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from app import database
from app.config import settings

logger = logging.getLogger(__name__)

# Strictly RAM-only store for short-lived OAuth tokens (never written to disk or SQLite)
_token_lock = threading.Lock()
_in_memory_job_tokens: dict[str, tuple[str, float]] = {}


def store_job_token(job_id: str, access_token: Optional[str]) -> None:
    if not access_token:
        return
    expires_at = time.time() + settings.session_ttl_seconds
    with _token_lock:
        _in_memory_job_tokens[job_id] = (access_token, expires_at)


def get_job_token(job_id: str) -> Optional[str]:
    now = time.time()
    with _token_lock:
        entry = _in_memory_job_tokens.get(job_id)
        if not entry:
            return None
        token, expires_at = entry
        if now >= expires_at:
            _in_memory_job_tokens.pop(job_id, None)
            return None
        return token


def clear_job_token(job_id: str) -> None:
    with _token_lock:
        _in_memory_job_tokens.pop(job_id, None)


def get_job_dir(job_id: str) -> Path:
    return settings.temp_dir / job_id


def get_current_dir(job_id: str) -> Path:
    return get_job_dir(job_id) / "current"


def ensure_job_dirs(job_id: str) -> Path:
    current_dir = get_current_dir(job_id)
    current_dir.mkdir(parents=True, exist_ok=True)
    return current_dir


def get_free_bytes(target_dir: Optional[Path] = None) -> int:
    path = target_dir or settings.temp_dir
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


def has_disk_headroom(min_free_bytes: Optional[int] = None) -> bool:
    required = min_free_bytes if min_free_bytes is not None else settings.min_free_bytes
    return get_free_bytes(settings.temp_dir) >= required


def cleanup_stale_sessions(
    active_job_id: Optional[str] = None,
    max_age_seconds: Optional[int] = None,
) -> int:
    """
    Delete leftover temporary session directories older than max_age_seconds (15 min)
    or belonging to completed/failed/orphaned jobs so /tmp starts clean.
    """
    if not settings.temp_dir.exists():
        return 0

    ttl = max_age_seconds if max_age_seconds is not None else settings.stale_session_max_age_seconds
    now = time.time()
    removed = 0

    for entry in list(settings.temp_dir.iterdir()):
        if not entry.is_dir():
            continue
        job_id = entry.name
        if active_job_id and job_id == active_job_id:
            continue

        try:
            age_seconds = now - entry.stat().st_mtime
        except OSError:
            age_seconds = ttl + 1

        job = database.get_job(job_id)
        is_finished = job is None or job.get("status") in ("completed", "failed")
        if age_seconds > ttl or is_finished:
            shutil.rmtree(entry, ignore_errors=True)
            if job is not None:
                database.update_job(job_id, session_cleared=1)
            clear_job_token(job_id)
            removed += 1

    if removed:
        logger.info("Cleaned up %d stale temporary session folder(s).", removed)
    return removed


def purge_job_files(job_id: str, mark_cleared: bool = True) -> None:
    job_dir = get_job_dir(job_id)
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    clear_job_token(job_id)
    if mark_cleared:
        database.update_job(job_id, session_cleared=1)


def purge_job_completely(job_id: str) -> bool:
    purge_job_files(job_id, mark_cleared=False)
    return database.delete_job_record(job_id)


async def periodic_cleanup_loop(stop_event: asyncio.Event, interval_seconds: int = 300) -> None:
    """Periodically purges expired job directories, tokens, and database records."""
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
