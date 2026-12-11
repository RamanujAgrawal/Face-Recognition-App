import asyncio
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, Header, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from app import database
from app.config import settings
from app.models import (
    ApiError,
    DeleteJobResponse,
    DownloadZipRequest,
    HealthResponse,
    JobCreateResponse,
    JobStatusResponse,
    MatchItem,
)
from app.services import cleanup_service, drive_service
from app.services.face_service import face_service
from app.services.job_runner import format_sse_frame, job_runner
from app.utils.zip_streamer import build_zip_stream

router = APIRouter(prefix="/api")


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def _match_row_to_item(job_id: str, row: dict) -> MatchItem:
    photo_id = row["id"]
    image_url = f"/api/jobs/{job_id}/photos/{photo_id}"
    thumb_url = f"/api/jobs/{job_id}/photos/{photo_id}?variant=thumb"
    return MatchItem(
        photo_id=photo_id,
        file_id=row["drive_file_id"],
        filename=row["output_filename"],
        original_name=row["original_name"],
        folder_path=row["folder_path"],
        similarity=row["similarity"],
        faces_detected=row["faces_detected"],
        width=row["width"],
        height=row["height"],
        image_url=image_url,
        thumb_url=thumb_url,
        preview_url=thumb_url,
    )


async def _save_upload_to_disk(upload: UploadFile, dest: Path, max_bytes: Optional[int] = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with open(dest, "wb") as out:
        while True:
            chunk = await upload.read(1024 * 512)
            if not chunk:
                break
            written += len(chunk)
            if max_bytes is not None and written > max_bytes:
                raise ApiError(
                    413,
                    "FILE_TOO_LARGE",
                    f"Uploaded file exceeds the {max_bytes // (1024 * 1024)} MB limit.",
                )
            out.write(chunk)


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    return HealthResponse(
        status="ok",
        model_loaded=face_service.is_loaded,
        model_pack=settings.insightface_model,
        api_key_configured=bool(settings.google_drive_api_key),
    )


@router.post("/jobs", status_code=202, response_model=JobCreateResponse)
async def create_scan_job(
    background_tasks: BackgroundTasks,
    drive_url: str = Form(...),
    threshold: float = Form(0.45),
    reference_images: Optional[list[UploadFile]] = File(default=None),
    reference_video: Optional[UploadFile] = File(default=None),
    authorization: Optional[str] = Header(default=None),
) -> JobCreateResponse:
    if not (0.30 <= threshold <= 0.70):
        raise ApiError(400, "INVALID_THRESHOLD", "Threshold must be between 0.30 and 0.70.")

    valid_images = [img for img in (reference_images or []) if img.filename]
    has_video = reference_video is not None and bool(reference_video.filename)

    if not valid_images and not has_video:
        raise ApiError(
            400,
            "MISSING_REFERENCE",
            "Upload 1 to 5 reference photos or record a short face video.",
        )

    if valid_images and has_video:
        raise ApiError(
            400,
            "AMBIGUOUS_REFERENCE",
            "Provide either reference photos or a reference video, not both.",
        )

    if len(valid_images) > settings.max_ref_images:
        raise ApiError(
            400,
            "TOO_MANY_REFERENCE_IMAGES",
            f"You can upload up to {settings.max_ref_images} reference photos.",
        )

    access_token = _extract_bearer_token(authorization)
    folder_id = drive_service.parse_drive_folder_id(drive_url)

    folder_meta = await asyncio.to_thread(
        drive_service.verify_folder_access,
        folder_id,
        access_token,
    )

    job_id = uuid.uuid4().hex
    ref_dir = settings.temp_dir / job_id / "refs"
    ref_dir.mkdir(parents=True, exist_ok=True)

    try:
        await face_service.ensure_loaded()
        if has_video and reference_video is not None:
            suffix = Path(reference_video.filename or "capture.webm").suffix or ".webm"
            video_path = ref_dir / f"reference{suffix}"
            await _save_upload_to_disk(
                reference_video,
                video_path,
                max_bytes=settings.max_ref_video_mb * 1024 * 1024,
            )
            target_embedding, samples_used = await asyncio.to_thread(
                face_service.extract_target_embedding_from_video,
                video_path,
            )
            reference_mode = "video"
        else:
            saved_paths: list[Path] = []
            filenames: list[str] = []
            for idx, upload in enumerate(valid_images):
                orig_name = upload.filename or f"ref_{idx}.jpg"
                ext = Path(orig_name).suffix.lower() or ".jpg"
                dest = ref_dir / f"ref_{idx}{ext}"
                await _save_upload_to_disk(upload, dest, max_bytes=20 * 1024 * 1024)
                saved_paths.append(dest)
                filenames.append(orig_name)

            target_embedding = await asyncio.to_thread(
                face_service.extract_target_embedding_from_images,
                saved_paths,
                filenames,
            )
            samples_used = len(saved_paths)
            reference_mode = "photos"
    finally:
        shutil.rmtree(ref_dir, ignore_errors=True)

    auth_mode = "oauth" if access_token else "api_key"
    database.create_job(
        job_id=job_id,
        auth_mode=auth_mode,
        reference_mode=reference_mode,
        folder_id=folder_meta["id"],
        folder_name=folder_meta["name"],
        threshold=threshold,
    )
    # Keep token strictly in RAM for on-demand Drive streaming during the session
    cleanup_service.store_job_token(job_id, access_token)

    background_tasks.add_task(
        job_runner.run_job,
        job_id,
        folder_meta["id"],
        threshold,
        target_embedding,
        access_token,
    )

    return JobCreateResponse(
        job_id=job_id,
        status="queued",
        auth_mode=auth_mode,
        reference_mode=reference_mode,
        reference_samples_used=samples_used,
        folder_id=folder_meta["id"],
        folder_name=folder_meta["name"],
    )


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str) -> JobStatusResponse:
    job = database.get_job(job_id)
    if not job:
        raise ApiError(404, "JOB_NOT_FOUND", "Scan session not found or already expired.")

    rows = database.list_matches(job_id)
    matches = [_match_row_to_item(job_id, row) for row in rows]

    return JobStatusResponse(
        job_id=job["id"],
        status=job["status"],
        stage=job["stage"],
        auth_mode=job["auth_mode"],
        reference_mode=job["reference_mode"],
        folder_id=job["folder_id"],
        folder_name=job["folder_name"],
        threshold=job["threshold"],
        discovered_files=job["discovered_files"],
        scanned_count=job["scanned_count"],
        total_count=job["total_count"],
        matched_count=job["matched_count"],
        skipped_count=job["skipped_count"],
        message=job["message"],
        error_code=job["error_code"],
        error_message=job["error_message"],
        session_cleared=bool(job["session_cleared"]),
        created_at=job["created_at"],
        completed_at=job["completed_at"],
        expires_at=job["expires_at"],
        matches=matches,
    )


@router.get("/jobs/{job_id}/events")
async def stream_job_events(job_id: str) -> StreamingResponse:
    job = database.get_job(job_id)
    if not job:
        raise ApiError(404, "JOB_NOT_FOUND", "Scan session not found or already expired.")

    async def _event_generator():
        q = job_runner.subscribe(job_id)
        try:
            latest = database.get_job(job_id)
            if latest:
                yield format_sse_frame(
                    "progress",
                    {
                        "status": latest["status"],
                        "stage": latest["stage"],
                        "discovered_files": latest["discovered_files"],
                        "scanned_count": latest["scanned_count"],
                        "total_count": latest["total_count"],
                        "matched_count": latest["matched_count"],
                        "skipped_count": latest["skipped_count"],
                        "message": latest["message"],
                    },
                )
                for row in database.list_matches(job_id):
                    yield format_sse_frame("match", _match_row_to_item(job_id, row).model_dump())

                if latest["status"] == "completed":
                    yield format_sse_frame(
                        "completed",
                        {
                            "status": "completed",
                            "scanned_count": latest["scanned_count"],
                            "total_count": latest["total_count"],
                            "matched_count": latest["matched_count"],
                            "skipped_count": latest["skipped_count"],
                            "expires_at": latest["expires_at"],
                            "message": latest["message"],
                        },
                    )
                    return

                if latest["status"] == "failed":
                    yield format_sse_frame(
                        "error",
                        {
                            "code": latest["error_code"] or "INTERNAL_ERROR",
                            "detail": latest["error_message"] or latest["message"],
                        },
                    )
                    return

            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=settings.sse_heartbeat_seconds)
                except asyncio.TimeoutError:
                    yield format_sse_frame("heartbeat", {"ts": time.time()})
                    continue

                if msg is None:
                    break
                yield format_sse_frame(msg["event"], msg["data"])
                if msg["event"] in ("completed", "error"):
                    break
        finally:
            job_runner.unsubscribe(job_id, q)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/jobs/{job_id}/photos/{photo_id}")
async def get_matched_photo(
    job_id: str,
    photo_id: str,
    variant: str = Query("full", pattern="^(full|thumb)$"),
    download: bool = Query(False),
    authorization: Optional[str] = Header(default=None),
):
    job = database.get_job(job_id)
    if not job:
        raise ApiError(404, "JOB_NOT_FOUND", "Scan session not found or already expired.")
    if job["session_cleared"]:
        raise ApiError(
            410,
            "SESSION_CLEARED",
            "Session was cleared after downloading the combined ZIP archive.",
        )

    match = database.get_match(job_id, photo_id)
    if not match:
        raise ApiError(404, "PHOTO_NOT_FOUND", "Matched photo not found.")

    raw_local = match.get("thumb_path") if variant == "thumb" else match.get("file_path")
    if raw_local and Path(raw_local).exists():
        headers = {}
        if download:
            headers["Content-Disposition"] = f'attachment; filename="{match["output_filename"]}"'
        return FileResponse(path=Path(raw_local), media_type="image/jpeg", headers=headers)

    access_token = _extract_bearer_token(authorization) or cleanup_service.get_job_token(job_id)
    size_px = 480 if variant == "thumb" else 2048
    chunk_iter, dl_name, media_type = await asyncio.to_thread(
        drive_service.stream_match_from_drive,
        file_id=match["drive_file_id"],
        thumbnail_link=match.get("thumbnail_link"),
        original_name=match["original_name"],
        access_token=access_token,
        size_px=size_px,
    )

    headers = {"Cache-Control": "private, max-age=300"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{dl_name}"'

    return StreamingResponse(chunk_iter, media_type=media_type, headers=headers)


@router.post("/jobs/{job_id}/download-zip")
async def download_matches_zip(
    job_id: str,
    body: Optional[DownloadZipRequest] = None,
    authorization: Optional[str] = Header(default=None),
) -> StreamingResponse:
    job = database.get_job(job_id)
    if not job:
        raise ApiError(404, "JOB_NOT_FOUND", "Scan session not found or already expired.")
    if job["session_cleared"]:
        raise ApiError(
            410,
            "SESSION_CLEARED",
            "Session was already cleared after your combined ZIP download.",
        )

    all_matches = database.list_matches(job_id)
    if not all_matches:
        raise ApiError(404, "NO_MATCHES_FOUND", "No matched photos are available to download.")

    requested_ids = [pid for pid in (body.photo_ids if body and body.photo_ids else []) if pid]
    if requested_ids:
        requested_set = set(requested_ids)
        selected_matches = [m for m in all_matches if m["id"] in requested_set]
        is_full_combined = len(selected_matches) == len(all_matches)
    else:
        selected_matches = all_matches
        is_full_combined = True

    if not selected_matches:
        raise ApiError(400, "NO_PHOTOS_SELECTED", "Select at least one photo to download.")

    access_token = _extract_bearer_token(authorization) or cleanup_service.get_job_token(job_id)
    zs, added_count = build_zip_stream(selected_matches, access_token=access_token)
    if added_count == 0:
        raise ApiError(404, "PHOTO_FILE_MISSING", "Selected photos are no longer available.")

    def _stream_and_cleanup():
        completed = False
        try:
            for chunk in zs:
                yield chunk
            completed = True
        finally:
            if completed and is_full_combined:
                cleanup_service.purge_job_files(job_id, mark_cleared=True)

    zip_filename = f"matched_photos_{job_id[:8]}.zip"
    headers = {
        "Content-Disposition": f'attachment; filename="{zip_filename}"',
        "X-Session-Cleared": "true" if is_full_combined else "false",
        "Access-Control-Expose-Headers": "Content-Disposition, X-Session-Cleared",
    }

    return StreamingResponse(
        _stream_and_cleanup(),
        media_type="application/zip",
        headers=headers,
    )


@router.delete("/jobs/{job_id}", response_model=DeleteJobResponse)
async def delete_job_session(job_id: str) -> DeleteJobResponse:
    deleted = cleanup_service.purge_job_completely(job_id)
    return DeleteJobResponse(deleted=deleted)
