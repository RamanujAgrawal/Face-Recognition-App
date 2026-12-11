import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

from app.config import settings

_db_lock = threading.Lock()


def _get_db_path() -> Path:
    db_path = settings.resolved_db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


@contextmanager
def _connect():
    with _db_lock:
        conn = sqlite3.connect(str(_get_db_path()), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    with _connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                auth_mode TEXT NOT NULL,
                reference_mode TEXT NOT NULL,
                folder_id TEXT NOT NULL,
                folder_name TEXT NOT NULL,
                threshold REAL NOT NULL,
                discovered_files INTEGER NOT NULL DEFAULT 0,
                scanned_count INTEGER NOT NULL DEFAULT 0,
                total_count INTEGER NOT NULL DEFAULT 0,
                matched_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                error_code TEXT,
                error_message TEXT,
                session_cleared INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                completed_at REAL,
                expires_at REAL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS matches (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL,
                drive_file_id TEXT NOT NULL,
                original_name TEXT NOT NULL,
                output_filename TEXT NOT NULL,
                folder_path TEXT NOT NULL,
                similarity REAL NOT NULL,
                faces_detected INTEGER NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                file_path TEXT NOT NULL DEFAULT '',
                thumb_path TEXT NOT NULL DEFAULT '',
                thumbnail_link TEXT,
                file_size INTEGER,
                created_at REAL NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE
            );
            """
        )
        # Lightweight migration for pre-existing local SQLite databases
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(matches);").fetchall()
        }
        if "thumbnail_link" not in existing_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN thumbnail_link TEXT;")
        if "file_size" not in existing_cols:
            conn.execute("ALTER TABLE matches ADD COLUMN file_size INTEGER;")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_matches_job_id ON matches(job_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_expires_at ON jobs(expires_at);")


def create_job(
    *,
    job_id: str,
    auth_mode: str,
    reference_mode: str,
    folder_id: str,
    folder_name: str,
    threshold: float,
) -> None:
    now = time.time()
    expires_at = now + settings.session_ttl_seconds
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO jobs (
                id, status, stage, auth_mode, reference_mode, folder_id, folder_name,
                threshold, message, created_at, expires_at
            )
            VALUES (?, 'queued', 'queued', ?, ?, ?, ?, ?, 'Waiting in processing queue...', ?, ?)
            """,
            (
                job_id,
                auth_mode,
                reference_mode,
                folder_id,
                folder_name,
                threshold,
                now,
                expires_at,
            ),
        )


def update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values())
    values.append(job_id)
    with _connect() as conn:
        conn.execute(f"UPDATE jobs SET {columns} WHERE id = ?", values)


def get_job(job_id: str) -> Optional[dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None


def insert_match(
    *,
    photo_id: str,
    job_id: str,
    drive_file_id: str,
    original_name: str,
    output_filename: str,
    folder_path: str,
    similarity: float,
    faces_detected: int,
    width: int,
    height: int,
    file_path: str = "",
    thumb_path: str = "",
    thumbnail_link: Optional[str] = None,
    file_size: Optional[int] = None,
) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO matches (
                id, job_id, drive_file_id, original_name, output_filename, folder_path,
                similarity, faces_detected, width, height, file_path, thumb_path,
                thumbnail_link, file_size, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                photo_id,
                job_id,
                drive_file_id,
                original_name,
                output_filename,
                folder_path,
                similarity,
                faces_detected,
                width,
                height,
                file_path,
                thumb_path,
                thumbnail_link,
                file_size,
                time.time(),
            ),
        )


def list_matches(job_id: str) -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM matches WHERE job_id = ? ORDER BY similarity DESC, created_at ASC",
            (job_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_match(job_id: str, photo_id: str) -> Optional[dict[str, Any]]:
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM matches WHERE job_id = ? AND id = ?",
            (job_id, photo_id),
        ).fetchone()
        return dict(row) if row else None


def delete_job_record(job_id: str) -> bool:
    with _connect() as conn:
        conn.execute("DELETE FROM matches WHERE job_id = ?", (job_id,))
        cur = conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0


def list_expired_job_ids(now_ts: float) -> list[str]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id FROM jobs WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (now_ts,),
        ).fetchall()
        return [row["id"] for row in rows]
