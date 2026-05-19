"""
EXIF reading and embedded JPEG preview extraction.

Supports JPEG, TIFF, and RAW formats (CR2, CR3, NEF, ARW, ORF, RW2, DNG, RAF).
For RAW files, we extract the embedded JPEG thumbnail for fast analysis —
we never decode the full RAW, so this stays quick even on large cards.
"""

from __future__ import annotations

import io
import struct
from datetime import datetime
from pathlib import Path
from typing import Optional

import exifread
from PIL import Image

# File extensions we'll handle
RAW_EXTENSIONS = {".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".dng", ".raf", ".pef", ".srw"}
JPEG_EXTENSIONS = {".jpg", ".jpeg"}
TIFF_EXTENSIONS = {".tif", ".tiff"}
ALL_EXTENSIONS = RAW_EXTENSIONS | JPEG_EXTENSIONS | TIFF_EXTENSIONS


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in ALL_EXTENSIONS


def read_exif(path: Path) -> dict:
    """
    Read EXIF tags from a file. Returns a dict of tag_name → value strings.
    Fast: uses exifread which doesn't decode image data.
    """
    try:
        with open(path, "rb") as f:
            tags = exifread.process_file(f, stop_tag="GPS GPSLongitude", details=False)
        return {str(k): str(v) for k, v in tags.items()}
    except Exception:
        return {}


def get_capture_datetime(path: Path, exif: dict | None = None) -> datetime:
    """
    Return the capture datetime from EXIF, falling back to file mtime.
    Tries: DateTimeOriginal → DateTime → file mtime.
    """
    if exif is None:
        exif = read_exif(path)

    for tag in ("EXIF DateTimeOriginal", "Image DateTime", "EXIF DateTimeDigitized"):
        raw = exif.get(tag, "")
        if raw:
            try:
                return datetime.strptime(raw.strip(), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                continue

    # Fall back to filesystem modification time
    return datetime.fromtimestamp(path.stat().st_mtime)


def get_camera_model(exif: dict) -> str:
    make = exif.get("Image Make", "").strip()
    model = exif.get("Image Model", "").strip()
    if make and model and not model.startswith(make):
        return f"{make} {model}"
    return model or make or "Unknown Camera"


def extract_preview_jpeg(path: Path, max_size: int = 1024) -> Optional[Image.Image]:
    """
    Extract and return a PIL Image suitable for sharpness/quality analysis.

    For JPEGs: opens directly and downsamples.
    For RAW files: tries rawpy first (gets the embedded full-size JPEG preview),
    then falls back to a manual JPEG-in-EXIF scan.

    max_size: longest edge of the returned image (keeps analysis fast).
    """
    suffix = path.suffix.lower()

    if suffix in JPEG_EXTENSIONS | TIFF_EXTENSIONS:
        return _open_and_resize(path, max_size)

    if suffix in RAW_EXTENSIONS:
        img = _extract_raw_preview_rawpy(path, max_size)
        if img is not None:
            return img
        img = _extract_raw_preview_scan(path, max_size)
        return img

    return None


def _open_and_resize(path: Path, max_size: int) -> Optional[Image.Image]:
    try:
        img = Image.open(path)
        img.thumbnail((max_size, max_size), Image.LANCZOS)
        return img.convert("L")  # grayscale for sharpness scoring
    except Exception:
        return None


def _extract_raw_preview_rawpy(path: Path, max_size: int) -> Optional[Image.Image]:
    """Use rawpy to extract the embedded JPEG preview (fast, no RAW decode)."""
    try:
        import rawpy
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
            if thumb.format == rawpy.ThumbFormat.JPEG:
                img = Image.open(io.BytesIO(thumb.data))
                img.thumbnail((max_size, max_size), Image.LANCZOS)
                return img.convert("L")
    except Exception:
        pass
    return None


def _extract_raw_preview_scan(path: Path, max_size: int) -> Optional[Image.Image]:
    """
    Fallback: scan the file for an embedded JPEG by looking for SOI/EOI markers.
    Handles files rawpy can't open (e.g. some CR3 or RAF variants).
    """
    SOI = b"\xff\xd8\xff"
    EOI = b"\xff\xd9"
    try:
        data = path.read_bytes()
        # Find the LARGEST jpeg blob (the full embedded preview, not the tiny thumbnail)
        best: bytes | None = None
        pos = 0
        while True:
            start = data.find(SOI, pos)
            if start == -1:
                break
            end = data.find(EOI, start)
            if end == -1:
                break
            blob = data[start: end + 2]
            if best is None or len(blob) > len(best):
                best = blob
            pos = end + 2

        if best:
            img = Image.open(io.BytesIO(best))
            img.thumbnail((max_size, max_size), Image.LANCZOS)
            return img.convert("L")
    except Exception:
        pass
    return None
