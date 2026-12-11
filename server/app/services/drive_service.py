import io
import json
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator, Optional

import httpx
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from app.config import settings
from app.models import ApiError

logger = logging.getLogger(__name__)

FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic"}

_FOLDER_ID_PATTERNS = [
    re.compile(r"/folders/([a-zA-Z0-9_-]{10,})"),
    re.compile(r"[?&]id=([a-zA-Z0-9_-]{10,})"),
]
_RAW_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{10,}$")
_THUMB_SIZE_RE = re.compile(r"=s\d+(?=$|[?&])")


@dataclass
class DriveImageEntry:
    file_id: str
    name: str
    extension: str
    folder_path: str
    size: Optional[int] = None
    thumbnail_link: Optional[str] = None


def parse_drive_folder_id(drive_url: str) -> str:
    raw = (drive_url or "").strip()
    if not raw:
        raise ApiError(400, "INVALID_DRIVE_URL", "Please enter a Google Drive folder URL.")

    if "/file/d/" in raw:
        raise ApiError(
            400,
            "NOT_A_FOLDER",
            "That looks like a single Google Drive file link. Please paste a Google Drive folder URL.",
        )

    for pattern in _FOLDER_ID_PATTERNS:
        match = pattern.search(raw)
        if match:
            return match.group(1)

    if _RAW_ID_PATTERN.match(raw):
        return raw

    raise ApiError(
        400,
        "INVALID_DRIVE_URL",
        "Could not extract a Google Drive folder ID from that URL. Example: https://drive.google.com/drive/folders/...",
    )


def rewrite_thumbnail_url(thumbnail_link: str, size_px: int) -> str:
    if _THUMB_SIZE_RE.search(thumbnail_link):
        return _THUMB_SIZE_RE.sub(f"=s{size_px}", thumbnail_link, count=1)
    if thumbnail_link.endswith("=s220"):
        return f"{thumbnail_link[:-5]}=s{size_px}"
    return f"{thumbnail_link}=s{size_px}"


def get_drive_service(access_token: Optional[str] = None):
    """Initialize Google Drive v3 client with OAuth access token or API Key fallback."""
    if access_token:
        creds = Credentials(token=access_token)
        return build("drive", "v3", credentials=creds, cache_discovery=False)

    if not settings.google_drive_api_key:
        raise ApiError(
            503,
            "API_KEY_NOT_CONFIGURED",
            "Server Google Drive API key is not configured for guest scans. Sign in with Google to scan folders with your account.",
        )

    return build(
        "drive",
        "v3",
        developerKey=settings.google_drive_api_key,
        cache_discovery=False,
    )


def _extract_error_reason(err: HttpError) -> str:
    try:
        payload = json.loads(err.content.decode("utf-8"))
        errors = payload.get("error", {}).get("errors", [])
        if errors:
            return str(errors[0].get("reason", ""))
    except Exception:
        pass
    return ""


def translate_http_error(err: HttpError, using_oauth: bool) -> ApiError:
    status = getattr(err.resp, "status", 500)
    reason = _extract_error_reason(err)

    if status == 401 and using_oauth:
        return ApiError(
            401,
            "DRIVE_TOKEN_EXPIRED",
            "Your Google Drive session expired. Please sign in with Google again to continue.",
        )

    if status in (403, 404):
        if not using_oauth:
            if reason in {"keyInvalid", "accessNotConfigured"}:
                return ApiError(
                    503,
                    "API_KEY_INVALID",
                    "Server Google Drive API key is invalid or Drive API is disabled. You can still sign in with Google to scan folders.",
                )
            if reason in {"dailyLimitExceeded", "userRateLimitExceeded", "rateLimitExceeded"}:
                return ApiError(
                    429,
                    "DRIVE_RATE_LIMITED",
                    "Google Drive API rate limit reached. Sign in with Google or try again shortly.",
                )
            return ApiError(
                403,
                "DRIVE_AUTH_REQUIRED",
                "This folder appears to be private or restricted. Sign in with Google to access private or shared folders, or set sharing to 'Anyone with the link'.",
            )

        return ApiError(
            status,
            "DRIVE_FOLDER_INACCESSIBLE",
            "Your Google account does not have permission to view this folder, or the folder link is invalid.",
        )

    if status == 429:
        return ApiError(
            429,
            "DRIVE_RATE_LIMITED",
            "Google Drive temporarily throttled requests. Please wait a moment and try again.",
        )

    return ApiError(
        502,
        "DRIVE_API_ERROR",
        f"Google Drive returned an unexpected error (HTTP {status}).",
    )


def _execute_with_retry(request_fn, using_oauth: bool, max_retries: int = 3):
    for attempt in range(max_retries):
        try:
            return request_fn()
        except HttpError as err:
            status = getattr(err.resp, "status", 500)
            if status in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
                time.sleep(1.5 * (2**attempt))
                continue
            raise translate_http_error(err, using_oauth) from err


def verify_folder_access(folder_id: str, access_token: Optional[str] = None) -> dict:
    using_oauth = bool(access_token)
    service = get_drive_service(access_token)

    meta = _execute_with_retry(
        lambda: service.files()
        .get(
            fileId=folder_id,
            fields="id,name,mimeType,shortcutDetails",
            supportsAllDrives=True,
        )
        .execute(),
        using_oauth=using_oauth,
    )

    if meta.get("mimeType") == SHORTCUT_MIME:
        target_id = meta.get("shortcutDetails", {}).get("targetId")
        if not target_id:
            raise ApiError(404, "DRIVE_FOLDER_INACCESSIBLE", "Folder shortcut target could not be resolved.")
        meta = _execute_with_retry(
            lambda: service.files()
            .get(
                fileId=target_id,
                fields="id,name,mimeType",
                supportsAllDrives=True,
            )
            .execute(),
            using_oauth=using_oauth,
        )

    if meta.get("mimeType") != FOLDER_MIME:
        raise ApiError(
            400,
            "NOT_A_FOLDER",
            "The provided Google Drive link does not point to a folder.",
        )

    return {"id": meta["id"], "name": meta.get("name") or "Google Drive Folder"}


def _infer_image_extension(name: str, mime_type: str) -> Optional[str]:
    suffix = Path(name).suffix.lower()
    if suffix in SUPPORTED_EXTENSIONS:
        return suffix

    mime_map = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/heic": ".heic",
        "image/heif": ".heic",
    }
    return mime_map.get(mime_type.lower())


def list_drive_images_recursive(
    root_folder_id: str,
    access_token: Optional[str] = None,
    on_progress: Optional[Callable[[int], None]] = None,
    service=None,
) -> list[DriveImageEntry]:
    """Recursively list supported images across nested folders and Shared Drives."""
    using_oauth = bool(access_token)
    drive = service or get_drive_service(access_token)

    results: list[DriveImageEntry] = []
    queue: deque[tuple[str, str]] = deque([(root_folder_id, "")])
    visited_folders: set[str] = set()

    while queue:
        current_id, current_path = queue.popleft()
        if current_id in visited_folders:
            continue
        visited_folders.add(current_id)

        page_token: Optional[str] = None
        while True:
            response = _execute_with_retry(
                lambda pt=page_token, cid=current_id: drive.files()
                .list(
                    q=f"'{cid}' in parents and trashed = false",
                    pageSize=settings.drive_page_size,
                    pageToken=pt,
                    fields="nextPageToken, files(id, name, mimeType, size, shortcutDetails, thumbnailLink)",
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute(),
                using_oauth=using_oauth,
            )

            for item in response.get("files", []):
                item_id = item["id"]
                item_name = item.get("name") or item_id
                mime_type = item.get("mimeType") or ""

                if mime_type == SHORTCUT_MIME:
                    shortcut = item.get("shortcutDetails") or {}
                    target_id = shortcut.get("targetId")
                    target_mime = shortcut.get("targetMimeType") or ""
                    if not target_id:
                        continue
                    item_id = target_id
                    mime_type = target_mime

                if mime_type == FOLDER_MIME:
                    sub_path = f"{current_path}/{item_name}" if current_path else item_name
                    if item_id not in visited_folders:
                        queue.append((item_id, sub_path))
                    continue

                ext = _infer_image_extension(item_name, mime_type)
                if ext:
                    raw_size = item.get("size")
                    try:
                        parsed_size = int(raw_size) if raw_size is not None else None
                    except (TypeError, ValueError):
                        parsed_size = None

                    results.append(
                        DriveImageEntry(
                            file_id=item_id,
                            name=item_name,
                            extension=ext,
                            folder_path=current_path or "/",
                            size=parsed_size,
                            thumbnail_link=item.get("thumbnailLink"),
                        )
                    )

            if on_progress:
                on_progress(len(results))

            page_token = response.get("nextPageToken")
            if not page_token:
                break

    return results


def download_drive_file_to_path(
    drive,
    file_id: str,
    dest_path: Path,
    using_oauth: bool,
    max_retries: int = 3,
) -> None:
    """Stream a Drive file directly to disk without holding the full file in RAM."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(max_retries):
        try:
            request = drive.files().get_media(fileId=file_id, supportsAllDrives=True)
            with io.FileIO(str(dest_path), "wb") as fh:
                downloader = MediaIoBaseDownload(fh, request, chunksize=1024 * 1024)
                done = False
                while not done:
                    _, done = downloader.next_chunk()
            return
        except HttpError as err:
            status = getattr(err.resp, "status", 500)
            if dest_path.exists():
                dest_path.unlink(missing_ok=True)
            if status in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
                time.sleep(1.5 * (2**attempt))
                continue
            raise translate_http_error(err, using_oauth) from err
        except Exception:
            if dest_path.exists():
                dest_path.unlink(missing_ok=True)
            raise


def _fetch_thumbnail_to_path(
    thumbnail_link: str,
    size_px: int,
    dest_path: Path,
    access_token: Optional[str],
) -> bool:
    url = rewrite_thumbnail_url(thumbnail_link, size_px)
    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code == 401 and access_token:
                    raise ApiError(
                        401,
                        "DRIVE_TOKEN_EXPIRED",
                        "Your Google Drive session expired. Please sign in with Google again to continue.",
                    )
                if resp.status_code != 200:
                    return False

                written = 0
                with open(dest_path, "wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        if chunk:
                            fh.write(chunk)
                            written += len(chunk)
                if written == 0:
                    dest_path.unlink(missing_ok=True)
                    return False
                return True
    except ApiError:
        dest_path.unlink(missing_ok=True)
        raise
    except Exception:
        dest_path.unlink(missing_ok=True)
        return False


def download_image_for_detection(
    drive,
    entry: DriveImageEntry,
    dest_path: Path,
    access_token: Optional[str],
) -> bool:
    """
    Download a lightweight preview (=s1280) via thumbnailLink for fast, low-RAM
    face detection. Falls back to files().get_media() only when thumbnailLink is
    missing or fails, skipping fallback files larger than 25 MB.
    """
    if entry.thumbnail_link:
        if _fetch_thumbnail_to_path(entry.thumbnail_link, 1280, dest_path, access_token):
            return True

    if entry.size is not None and entry.size > settings.max_fallback_file_bytes:
        logger.info(
            "Skipping fallback download for %s (%d bytes > 25 MB limit).",
            entry.name,
            entry.size,
        )
        return False

    download_drive_file_to_path(
        drive=drive,
        file_id=entry.file_id,
        dest_path=dest_path,
        using_oauth=bool(access_token),
    )
    return True


def iter_drive_media_chunks(
    file_id: str,
    access_token: Optional[str],
    chunk_size: int = 524288,
) -> Iterator[bytes]:
    """Stream raw bytes from Drive files().get_media() without buffering the file in RAM."""
    using_oauth = bool(access_token)
    drive = get_drive_service(access_token)
    request = drive.files().get_media(fileId=file_id, supportsAllDrives=True)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request, chunksize=chunk_size)

    done = False
    while not done:
        buf.seek(0)
        buf.truncate(0)
        try:
            _, done = downloader.next_chunk()
        except HttpError as err:
            raise translate_http_error(err, using_oauth) from err
        chunk = buf.getvalue()
        if chunk:
            yield chunk


def stream_match_from_drive(
    *,
    file_id: str,
    thumbnail_link: Optional[str],
    original_name: str,
    access_token: Optional[str],
    size_px: int = 2048,
) -> tuple[Iterator[bytes], str, str]:
    """
    Stream a matched image directly from Google Drive on demand.
    Prefers thumbnailLink (=s{size_px}) JPEG streaming, falling back to chunked
    files().get_media(). Returns (byte_iterator, download_filename, media_type).
    """
    stem = Path(original_name).stem or file_id

    if thumbnail_link:
        url = rewrite_thumbnail_url(thumbnail_link, size_px)
        headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
        client = httpx.Client(timeout=45.0, follow_redirects=True)
        req = client.build_request("GET", url, headers=headers)
        resp = client.send(req, stream=True)
        if resp.status_code == 200:
            def _iter_thumb_and_close() -> Iterator[bytes]:
                try:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        if chunk:
                            yield chunk
                finally:
                    resp.close()
                    client.close()

            return _iter_thumb_and_close(), f"{stem}.jpg", "image/jpeg"

        status = resp.status_code
        resp.close()
        client.close()
        if status == 401 and access_token:
            raise ApiError(
                401,
                "DRIVE_TOKEN_EXPIRED",
                "Your Google Drive session expired. Please sign in with Google again.",
            )

    ext = Path(original_name).suffix.lower()
    fallback_name = f"{stem}{ext}" if ext else f"{stem}.jpg"
    fallback_mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "application/octet-stream"
    return iter_drive_media_chunks(file_id, access_token), fallback_name, fallback_mime
