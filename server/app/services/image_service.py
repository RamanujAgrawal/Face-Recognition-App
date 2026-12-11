from pathlib import Path

import numpy as np
import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()


def _to_rgb(img: Image.Image) -> Image.Image:
    """Convert any PIL image mode to RGB cleanly, compositing alpha on white."""
    if img.mode == "RGB":
        return img
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[3])
        rgba.close()
        return background
    return img.convert("RGB")


def load_for_inference(path: Path, max_edge: int = 1024) -> np.ndarray:
    """
    Open an image from disk with minimal RAM footprint:
    - Apply JPEG DCT draft() scaling when applicable
    - Respect EXIF orientation
    - Downscale longest edge to max_edge
    - Return contiguous BGR uint8 ndarray for InsightFace
    """
    with Image.open(path) as raw_img:
        if raw_img.format == "JPEG":
            try:
                raw_img.draft("RGB", (max_edge, max_edge))
            except Exception:
                pass

        transposed = ImageOps.exif_transpose(raw_img)
        rgb_img = _to_rgb(transposed)
        if transposed is not raw_img and transposed is not rgb_img:
            transposed.close()

        try:
            rgb_img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            rgb_arr = np.asarray(rgb_img, dtype=np.uint8)
            return np.ascontiguousarray(rgb_arr[:, :, ::-1])
        finally:
            if rgb_img is not raw_img:
                rgb_img.close()


def save_matched_jpg(
    src_path: Path,
    dest_path: Path,
    thumb_path: Path,
    quality: int = 88,
    thumb_max_edge: int = 360,
    max_edge: int = 2048,
) -> tuple[int, int]:
    """
    Convert the matched original image on disk to high-quality web-resolution RGB
    JPEG (max 2048px longest edge, stripping bloated EXIF thumbnails while preserving
    visual orientation) and generate a lightweight gallery thumbnail. Returns (width, height).
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    thumb_path.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src_path) as raw_img:
        transposed = ImageOps.exif_transpose(raw_img)
        rgb_img = _to_rgb(transposed)
        if transposed is not raw_img and transposed is not rgb_img:
            transposed.close()

        try:
            rgb_img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
            width, height = rgb_img.size
            rgb_img.save(dest_path, format="JPEG", quality=quality, optimize=True)

            thumb_img = rgb_img.copy()
            try:
                thumb_img.thumbnail((thumb_max_edge, thumb_max_edge), Image.Resampling.LANCZOS)
                thumb_img.save(thumb_path, format="JPEG", quality=82, optimize=True)
            finally:
                thumb_img.close()

            return width, height
        finally:
            if rgb_img is not raw_img:
                rgb_img.close()
