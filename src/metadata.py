"""
EXIF reading and embedded JPEG preview extraction.

Supports JPEG, TIFF, and RAW formats (CR2, CR3, NEF, ARW, ORF, RW2, DNG, RAF).
For RAW files we extract the embedded JPEG preview for fast analysis.
CR3: Canon CR3 uses ISOBMFF. We walk the box tree to find PRVW before
falling back to a generic JPEG scan.
"""

from __future__ import annotations

import io
import struct
from datetime import datetime
from pathlib import Path
from typing import Optional

import exifread
from PIL import Image

RAW_EXTENSIONS = {".cr2", ".cr3", ".nef", ".arw", ".orf", ".rw2", ".dng", ".raf", ".pef", ".srw"}
JPEG_EXTENSIONS = {".jpg", ".jpeg"}
TIFF_EXTENSIONS = {".tif", ".tiff"}
ALL_EXTENSIONS = RAW_EXTENSIONS | JPEG_EXTENSIONS | TIFF_EXTENSIONS


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in ALL_EXTENSIONS


def read_exif(path: Path) -> dict:
    try:
        with open(path, "rb") as f:
            tags = exifread.process_file(f, stop_tag="GPS GPSLongitude", details=False)
        return {str(k): str(v) for k, v in tags.items()}
    except Exception:
        return {}


def get_capture_datetime(path: Path, exif: dict | None = None) -> datetime:
    if exif is None:
        exif = read_exif(path)
    for tag in ("EXIF DateTimeOriginal", "Image DateTime", "EXIF DateTimeDigitized"):
        raw = exif.get(tag, "")
        if raw:
            try:
                return datetime.strptime(raw.strip(), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                continue
    return datetime.fromtimestamp(path.stat().st_mtime)


def get_camera_model(exif: dict) -> str:
    make = exif.get("Image Make", "").strip()
    model = exif.get("Image Model", "").strip()
    if make and model and not model.startswith(make):
        return f"{make} {model}"
    return model or make or "Unknown Camera"


def extract_preview_jpeg(path: Path, max_size: int = 1024) -> Optional[Image.Image]:
    """
    Return a grayscale PIL Image for sharpness analysis.
    Strategy: rawpy -> CR3 ISOBMFF parser -> generic JPEG scan.
    """
    suffix = path.suffix.lower()
    if suffix in JPEG_EXTENSIONS | TIFF_EXTENSIONS:
        return _open_and_resize(path, max_size)
    if suffix in RAW_EXTENSIONS:
        img = _extract_raw_preview_rawpy(path, max_size)
        if img is not None:
            return img
        return _extract_raw_preview_scan(path, max_size)
    return None


def _open_and_resize(path: Path, max_size: int) -> Optional[Image.Image]:
    try:
        img = Image.open(path)
        img.thumbnail((max_size, max_size), Image.LANCZOS)
        return img.convert("L")
    except Exception:
        return None


def _extract_raw_preview_rawpy(path: Path, max_size: int) -> Optional[Image.Image]:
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


# Canon CR3 ISOBMFF preview UUID
_CR3_PREVIEW_UUID = bytes.fromhex("eaf42b5e1c984b88b9fbb7dc406e4d16")


def _isobmff_walk(data: bytes, start: int, end: int) -> Optional[bytes]:
    """Recursively walk ISOBMFF boxes, return first PRVW JPEG found."""
    p = start
    while p + 8 <= end:
        try:
            box_size = struct.unpack(">I", data[p: p + 4])[0]
            box_type = data[p + 4: p + 8]
            if box_size == 1:
                if p + 16 > end:
                    break
                box_size = struct.unpack(">Q", data[p + 8: p + 16])[0]
                header = 16
            elif box_size == 0:
                box_size = end - p
                header = 8
            else:
                header = 8
            if box_size < header or p + box_size > end:
                break
            box_end = p + box_size
            payload = p + header
            if box_type == b"uuid" and payload + 16 <= box_end:
                uuid_bytes = data[payload: payload + 16]
                if uuid_bytes == _CR3_PREVIEW_UUID:
                    result = _isobmff_walk(data, payload + 16, box_end)
                    if result is not None:
                        return result
            elif box_type == b"PRVW":
                soi = data.find(b"\xff\xd8\xff", payload, box_end)
                if soi >= 0:
                    return data[soi:box_end]
            p = box_end
        except struct.error:
            break
    return None


def _extract_cr3_preview(data: bytes, max_size: int) -> Optional[Image.Image]:
    jpeg_bytes = _isobmff_walk(data, 0, len(data))
    if jpeg_bytes:
        try:
            img = Image.open(io.BytesIO(jpeg_bytes))
            img.load()
            img.thumbnail((max_size, max_size), Image.LANCZOS)
            return img.convert("L")
        except Exception:
            pass
    return None


def _extract_raw_preview_scan(path: Path, max_size: int) -> Optional[Image.Image]:
    """
    Find all JPEG SOI markers; let PIL decode from each (PIL finds the real EOI).
    Keep candidate with most pixels = full embedded preview.
    CR3 gets the ISOBMFF walk first.
    """
    SOI = b"\xff\xd8\xff"
    try:
        data = path.read_bytes()
        if path.suffix.lower() == ".cr3":
            img = _extract_cr3_preview(data, max_size)
            if img is not None:
                return img
        best: Optional[Image.Image] = None
        best_area = 0
        pos = 0
        while True:
            start = data.find(SOI, pos)
            if start == -1:
                break
            try:
                candidate = Image.open(io.BytesIO(data[start:]))
                candidate.load()
                area = candidate.width * candidate.height
                if area > best_area:
                    best_area = area
                    best = candidate.copy()
            except Exception:
                pass
            pos = start + 3
        if best:
            best.thumbnail((max_size, max_size), Image.LANCZOS)
            return best.convert("L")
    except Exception:
        pass
    return None
