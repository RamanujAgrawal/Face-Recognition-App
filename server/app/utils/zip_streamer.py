from pathlib import Path
from typing import Iterable, Optional

import zipstream

from app.services import drive_service


def _deduplicate_filename(filename: str, used_names: set[str]) -> str:
    if filename not in used_names:
        used_names.add(filename)
        return filename

    stem = Path(filename).stem
    suffix = Path(filename).suffix or ".jpg"
    counter = 2
    while True:
        candidate = f"{stem} ({counter}){suffix}"
        if candidate not in used_names:
            used_names.add(candidate)
            return candidate
        counter += 1


def build_zip_stream(
    matches: Iterable[dict],
    access_token: Optional[str] = None,
) -> tuple[zipstream.ZipStream, int]:
    """
    Build a zero-RAM streaming ZIP archive using ZIP_STORED that streams each
    matched file directly from Google Drive on demand (or from disk if cached).
    Returns (ZipStream, entry_count).
    """
    zs = zipstream.ZipStream(compress_type=zipstream.ZIP_STORED)
    used_names: set[str] = set()
    added_count = 0

    for match in matches:
        raw_path = match.get("file_path") or ""
        if raw_path and Path(raw_path).exists():
            arcname = _deduplicate_filename(match["output_filename"], used_names)
            zs.add_path(raw_path, arcname=arcname)
            added_count += 1
            continue

        drive_file_id = match.get("drive_file_id")
        if not drive_file_id:
            continue

        original_name = match.get("original_name") or match.get("output_filename") or f"{drive_file_id}.jpg"
        thumbnail_link = match.get("thumbnail_link")

        # Determine arcname ahead of streaming (JPEGs when thumbnail_link is used)
        stem = Path(original_name).stem or drive_file_id
        ext = Path(original_name).suffix.lower()
        target_name = f"{stem}.jpg" if thumbnail_link or ext in (".jpg", ".jpeg", "") else f"{stem}{ext}"
        arcname = _deduplicate_filename(target_name, used_names)

        def _make_drive_iter(
            fid: str = drive_file_id,
            tlink: Optional[str] = thumbnail_link,
            orig: str = original_name,
        ):
            def _generator():
                chunks, _, _ = drive_service.stream_match_from_drive(
                    file_id=fid,
                    thumbnail_link=tlink,
                    original_name=orig,
                    access_token=access_token,
                    size_px=2048,
                )
                yield from chunks

            return _generator()

        zs.add(_make_drive_iter(), arcname=arcname)
        added_count += 1

    return zs, added_count
