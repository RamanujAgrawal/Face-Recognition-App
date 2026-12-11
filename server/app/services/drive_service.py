import io
import json
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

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
SUPPORTED_MIME_TYPES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/heic",
    "image/heif",
}

_FOLDER_ID_PATTERNS = [
    re.compile(r"/folders/([a-zA-Z0-9_-]{10,})"),
    re.compile(r"[?&]id=([a-zA-Z0-9_-]{10,})"),
]
_RAW_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{10,}$")


@dataclass
class DriveImageEntry:
    file_id: str
    name: str
    extension: str
    folder_path: str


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
                    fields="nextPageToken, files(id, name, mimeType, shortcutDetails)",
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
                    results.append(
                        DriveImageEntry(
                            file_id=item_id,
                            name=item_name,
                            extension=ext,
                            folder_path=current_path or "/",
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
