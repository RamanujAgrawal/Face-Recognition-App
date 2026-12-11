from pathlib import Path
from typing import Iterable

import zipstream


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


def build_zip_stream(matches: Iterable[dict]) -> tuple[zipstream.ZipStream, int]:
    """
    Build a zero-RAM streaming ZIP archive using ZIP_STORED (JPEGs are already
    compressed) and deduplicated filenames across Drive subfolders.
    """
    zs = zipstream.ZipStream(sized=True, compress_type=zipstream.ZIP_STORED)
    used_names: set[str] = set()

    for match in matches:
        file_path = Path(match["file_path"])
        if not file_path.exists():
            continue
        arcname = _deduplicate_filename(match["output_filename"], used_names)
        zs.add_path(str(file_path), arcname=arcname)

    return zs, len(zs)
