import asyncio
import gc
import json
import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app import database
from app.config import settings
from app.models import ApiError
from app.services import cleanup_service, drive_service, image_service
from app.services.face_service import face_service

logger = logging.getLogger(__name__)


class JobRunner:
    """Sequential, memory-bounded background processor with SSE event broadcasting."""

    def __init__(self) -> None:
        self._semaphore = asyncio.Semaphore(1)
        self._subscribers: dict[str, list[asyncio.Queue[Optional[dict[str, Any]]]]] = {}

    def subscribe(self, job_id: str) -> asyncio.Queue[Optional[dict[str, Any]]]:
        q: asyncio.Queue[Optional[dict[str, Any]]] = asyncio.Queue(maxsize=256)
        self._subscribers.setdefault(job_id, []).append(q)
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue[Optional[dict[str, Any]]]) -> None:
        listeners = self._subscribers.get(job_id)
        if not listeners:
            return
        if q in listeners:
            listeners.remove(q)
        if not listeners:
            self._subscribers.pop(job_id, None)

    def _emit(self, job_id: str, event: str, data: dict[str, Any]) -> None:
        listeners = self._subscribers.get(job_id, [])
        payload = {"event": event, "data": data}
        for q in list(listeners):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                # Drop oldest progress message if a slow client lags behind
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except Exception:
                    pass

    def _close_stream(self, job_id: str) -> None:
        for q in list(self._subscribers.get(job_id, [])):
            try:
                q.put_nowait(None)
            except asyncio.QueueFull:
                pass

    @staticmethod
    def _format_progress_message(scanned: int, total: int, matched: int) -> str:
        return f"Scanned {scanned:,} / {total:,} photos • Found {matched:,} matches"

    async def run_job(
        self,
        job_id: str,
        folder_id: str,
        threshold: float,
        target_embedding: np.ndarray,
        access_token: Optional[str],
    ) -> None:
        using_oauth = bool(access_token)
        drive_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"drive-{job_id[:8]}")
        loop = asyncio.get_running_loop()

        try:
            async with self._semaphore:
                current_dir, matches_dir = cleanup_service.ensure_job_dirs(job_id)
                database.update_job(
                    job_id,
                    status="processing",
                    stage="discovering",
                    message="Indexing Google Drive folders...",
                )
                self._emit(
                    job_id,
                    "progress",
                    {
                        "status": "processing",
                        "stage": "discovering",
                        "discovered_files": 0,
                        "scanned_count": 0,
                        "total_count": 0,
                        "matched_count": 0,
                        "skipped_count": 0,
                        "message": "Indexing Google Drive folders...",
                    },
                )

                # Create dedicated Drive client on the single dedicated Drive I/O thread
                drive_client = await loop.run_in_executor(
                    drive_executor,
                    drive_service.get_drive_service,
                    access_token,
                )

                def _on_discover(count: int) -> None:
                    database.update_job(
                        job_id,
                        discovered_files=count,
                        message=f"Found {count:,} photos in Drive folders...",
                    )
                    loop.call_soon_threadsafe(
                        self._emit,
                        job_id,
                        "progress",
                        {
                            "status": "processing",
                            "stage": "discovering",
                            "discovered_files": count,
                            "scanned_count": 0,
                            "total_count": 0,
                            "matched_count": 0,
                            "skipped_count": 0,
                            "message": f"Found {count:,} photos in Drive folders...",
                        },
                    )

                entries = await loop.run_in_executor(
                    drive_executor,
                    lambda: drive_service.list_drive_images_recursive(
                        root_folder_id=folder_id,
                        access_token=access_token,
                        on_progress=_on_discover,
                        service=drive_client,
                    ),
                )

                total_count = len(entries)
                database.update_job(
                    job_id,
                    stage="scanning",
                    discovered_files=total_count,
                    total_count=total_count,
                    message=self._format_progress_message(0, total_count, 0),
                )

                if total_count == 0:
                    completed_at = time.time()
                    expires_at = completed_at + settings.session_ttl_seconds
                    database.update_job(
                        job_id,
                        status="completed",
                        stage="completed",
                        message="No supported image files (.jpg, .png, .webp, .heic) found in this folder.",
                        completed_at=completed_at,
                        expires_at=expires_at,
                    )
                    self._emit(
                        job_id,
                        "completed",
                        {
                            "status": "completed",
                            "scanned_count": 0,
                            "total_count": 0,
                            "matched_count": 0,
                            "skipped_count": 0,
                            "expires_at": expires_at,
                            "message": "No supported image files found in this folder.",
                        },
                    )
                    return

                queue: asyncio.Queue[Optional[tuple[drive_service.DriveImageEntry, Path]]] = asyncio.Queue(
                    maxsize=3
                )
                counters = {"scanned": 0, "matched": 0, "skipped": 0}
                producer_error: Optional[BaseException] = None

                async def _producer() -> None:
                    nonlocal producer_error
                    try:
                        for entry in entries:
                            waited = 0
                            while not cleanup_service.has_disk_headroom():
                                if waited >= 30:
                                    raise ApiError(
                                        507,
                                        "DISK_LIMIT_REACHED",
                                        "Server temporary storage exceeded 80% capacity.",
                                    )
                                await asyncio.sleep(1.0)
                                waited += 1

                            local_path = current_dir / f"{entry.file_id}{entry.extension}"
                            await loop.run_in_executor(
                                drive_executor,
                                drive_service.download_drive_file_to_path,
                                drive_client,
                                entry.file_id,
                                local_path,
                                using_oauth,
                            )
                            await queue.put((entry, local_path))
                    except BaseException as exc:
                        producer_error = exc
                    finally:
                        await queue.put(None)

                async def _consumer() -> None:
                    while True:
                        item = await queue.get()
                        if item is None:
                            queue.task_done()
                            break

                        entry, local_path = item
                        try:
                            bgr = await asyncio.to_thread(
                                image_service.load_for_inference,
                                local_path,
                                settings.max_image_edge,
                            )
                            similarity, faces_detected = await asyncio.to_thread(
                                face_service.score_image,
                                bgr,
                                target_embedding,
                            )
                            del bgr

                            if faces_detected > 0 and similarity >= threshold:
                                photo_id = uuid.uuid4().hex[:12]
                                output_filename = f"{Path(entry.name).stem}.jpg"
                                dest_path = matches_dir / f"{photo_id}.jpg"
                                thumb_path = matches_dir / f"{photo_id}_thumb.jpg"

                                width, height = await asyncio.to_thread(
                                    image_service.save_matched_jpg,
                                    local_path,
                                    dest_path,
                                    thumb_path,
                                    settings.output_jpg_quality,
                                    settings.thumb_max_edge,
                                )

                                database.insert_match(
                                    photo_id=photo_id,
                                    job_id=job_id,
                                    drive_file_id=entry.file_id,
                                    original_name=entry.name,
                                    output_filename=output_filename,
                                    folder_path=entry.folder_path,
                                    similarity=round(similarity, 4),
                                    faces_detected=faces_detected,
                                    width=width,
                                    height=height,
                                    file_path=str(dest_path),
                                    thumb_path=str(thumb_path),
                                )
                                counters["matched"] += 1
                                self._emit(
                                    job_id,
                                    "match",
                                    {
                                        "photo_id": photo_id,
                                        "filename": output_filename,
                                        "original_name": entry.name,
                                        "folder_path": entry.folder_path,
                                        "similarity": round(similarity, 4),
                                        "faces_detected": faces_detected,
                                        "width": width,
                                        "height": height,
                                        "image_url": f"/api/jobs/{job_id}/photos/{photo_id}",
                                        "thumb_url": f"/api/jobs/{job_id}/photos/{photo_id}?variant=thumb",
                                    },
                                )
                        except Exception as exc:
                            counters["skipped"] += 1
                            logger.debug("Skipped image %s: %s", entry.name, exc)
                        finally:
                            local_path.unlink(missing_ok=True)
                            counters["scanned"] += 1
                            if counters["scanned"] % settings.gc_interval_images == 0:
                                gc.collect()

                            msg = self._format_progress_message(
                                counters["scanned"],
                                total_count,
                                counters["matched"],
                            )
                            database.update_job(
                                job_id,
                                scanned_count=counters["scanned"],
                                matched_count=counters["matched"],
                                skipped_count=counters["skipped"],
                                message=msg,
                            )
                            self._emit(
                                job_id,
                                "progress",
                                {
                                    "status": "processing",
                                    "stage": "scanning",
                                    "discovered_files": total_count,
                                    "scanned_count": counters["scanned"],
                                    "total_count": total_count,
                                    "matched_count": counters["matched"],
                                    "skipped_count": counters["skipped"],
                                    "message": msg,
                                },
                            )
                            queue.task_done()

                await asyncio.gather(_producer(), _consumer())

                if producer_error is not None:
                    raise producer_error

                completed_at = time.time()
                expires_at = completed_at + settings.session_ttl_seconds
                final_msg = self._format_progress_message(
                    counters["scanned"],
                    total_count,
                    counters["matched"],
                )
                database.update_job(
                    job_id,
                    status="completed",
                    stage="completed",
                    scanned_count=counters["scanned"],
                    matched_count=counters["matched"],
                    skipped_count=counters["skipped"],
                    message=final_msg,
                    completed_at=completed_at,
                    expires_at=expires_at,
                )
                self._emit(
                    job_id,
                    "completed",
                    {
                        "status": "completed",
                        "scanned_count": counters["scanned"],
                        "total_count": total_count,
                        "matched_count": counters["matched"],
                        "skipped_count": counters["skipped"],
                        "expires_at": expires_at,
                        "message": final_msg,
                    },
                )

        except ApiError as api_err:
            database.update_job(
                job_id,
                status="failed",
                stage="error",
                error_code=api_err.code,
                error_message=api_err.detail,
                message=api_err.detail,
            )
            self._emit(
                job_id,
                "error",
                {"code": api_err.code, "detail": api_err.detail},
            )
        except Exception as exc:
            logger.exception("Unexpected error during job %s", job_id)
            detail = f"Unexpected processing error: {exc}"
            database.update_job(
                job_id,
                status="failed",
                stage="error",
                error_code="INTERNAL_ERROR",
                error_message=detail,
                message=detail,
            )
            self._emit(
                job_id,
                "error",
                {"code": "INTERNAL_ERROR", "detail": detail},
            )
        finally:
            # Never retain OAuth tokens in memory once the job completes or fails
            access_token = None
            drive_executor.shutdown(wait=True)
            gc.collect()
            self._close_stream(job_id)


def format_sse_frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


job_runner = JobRunner()
