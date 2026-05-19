"""
Core import pipeline: folder creation, file copy, checksum verification, XMP writing.

Design principles:
  - Never modifies source files
  - Verifies every copy with SHA-256 before marking done
  - Emits progress via a callback so the UI can stay responsive
  - Skips files that already exist at destination (by name + size)
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import metadata as meta
from .xmp import XMPData, build_xmp_from_session, write_sidecar, ColorLabel


@dataclass
class ImportSession:
    """Everything the user configured for this import run."""
    source_folder: Path
    destination_root: Path
    label: str                          # Client / event name, e.g. "SmithWedding"
    shoot_type: str = ""                # e.g. "Wedding", "Portrait", "Event"
    photographer_name: str = ""
    copyright_template: str = "© {year} {name}"
    extra_keywords: list[str] = field(default_factory=list)
    date_override: Optional[datetime] = None   # If set, use instead of EXIF date
    open_in_lightroom: bool = False
    lightroom_path: str = ""


@dataclass
class FileResult:
    source: Path
    destination: Optional[Path] = None
    xmp_path: Optional[Path] = None
    skipped: bool = False          # Already existed at dest
    verified: bool = False         # SHA-256 match confirmed
    error: Optional[str] = None
    rating: int = 0
    color_label: str = ColorLabel.NONE
    sharpness_score: float = 0.0
    burst_group: Optional[int] = None
    is_burst_pick: bool = False


@dataclass
class ImportResult:
    session: ImportSession
    destination_folder: Path
    files: list[FileResult] = field(default_factory=list)

    @property
    def copied(self) -> int:
        return sum(1 for f in self.files if f.destination and not f.skipped and not f.error)

    @property
    def skipped(self) -> int:
        return sum(1 for f in self.files if f.skipped)

    @property
    def errors(self) -> list[FileResult]:
        return [f for f in self.files if f.error]


# ─── Progress callback type ─────────────────────────────────────────────────

ProgressCallback = Callable[[int, int, str], None]
# (current, total, current_filename)


# ─── Folder naming ──────────────────────────────────────────────────────────

def build_destination_folder(
    root: Path,
    capture_date: datetime,
    label: str,
) -> Path:
    """
    Returns: root / YYYY / YYYY-MM-DD_Label
    e.g.:    /Photos/2026/2026-05-18_SmithWedding
    """
    year_str = capture_date.strftime("%Y")
    date_str = capture_date.strftime("%Y-%m-%d")
    folder_name = f"{date_str}_{label}" if label else date_str
    return root / year_str / folder_name


# ─── Hashing ────────────────────────────────────────────────────────────────

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _already_copied(src: Path, dest: Path) -> bool:
    """Quick pre-check: same name and size means we've seen this file."""
    if not dest.exists():
        return False
    return src.stat().st_size == dest.stat().st_size


# ─── Main import function ────────────────────────────────────────────────────

def run_import(
    session: ImportSession,
    file_results: list[FileResult],
    progress: Optional[ProgressCallback] = None,
) -> ImportResult:
    """
    Execute the import: copy files, write XMP sidecars.

    file_results must already be populated by the analyzer (ratings, labels,
    burst info, sharpness scores). This function just copies and writes XMP.

    Emits progress(current, total, filename) for each file processed.
    """
    total = len(file_results)
    result = ImportResult(
        session=session,
        destination_folder=Path(),  # filled below per file (date may vary)
        files=file_results,
    )

    # Determine the primary destination folder from the first file's date
    first_date = _get_date_for_file(file_results[0].source, session) if file_results else datetime.now()
    primary_dest = build_destination_folder(session.destination_root, first_date, session.label)
    result.destination_folder = primary_dest

    for i, fr in enumerate(file_results):
        filename = fr.source.name
        if progress:
            progress(i, total, filename)

        try:
            # 1. Determine destination (files may span midnight → different date folders)
            capture_dt = _get_date_for_file(fr.source, session)
            dest_folder = build_destination_folder(session.destination_root, capture_dt, session.label)
            dest_folder.mkdir(parents=True, exist_ok=True)
            dest_path = dest_folder / filename

            # 2. Skip if already there
            if _already_copied(fr.source, dest_path):
                fr.skipped = True
                fr.destination = dest_path
                continue

            # 3. Copy
            shutil.copy2(fr.source, dest_path)

            # 4. Verify
            if _sha256(fr.source) == _sha256(dest_path):
                fr.verified = True
            else:
                dest_path.unlink(missing_ok=True)
                fr.error = "Checksum mismatch — file removed from destination"
                continue

            fr.destination = dest_path

            # 5. Write XMP sidecar
            exif = meta.read_exif(fr.source)
            camera = meta.get_camera_model(exif)
            xmp_data = build_xmp_from_session(
                capture_date=capture_dt,
                label=session.label,
                shoot_type=session.shoot_type,
                photographer_name=session.photographer_name,
                copyright_template=session.copyright_template,
                extra_keywords=session.extra_keywords,
                camera_model=camera,
                rating=fr.rating,
                color_label=fr.color_label,
            )
            fr.xmp_path = write_sidecar(dest_path, xmp_data)

        except Exception as e:
            fr.error = str(e)

    if progress:
        progress(total, total, "Done")

    return result


def scan_source_folder(folder: Path) -> list[Path]:
    """
    Return all supported image files in folder (non-recursive by default —
    cameras don't nest folders arbitrarily, but DCIM subfolders are included).
    Sorted by filename (which is effectively chronological for camera files).
    """
    files: list[Path] = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and meta.is_supported(p):
            files.append(p)
    return files


def _get_date_for_file(path: Path, session: ImportSession) -> datetime:
    if session.date_override:
        return session.date_override
    return meta.get_capture_datetime(path)


def open_in_lightroom(folder: Path, lightroom_path: str) -> None:
    """Launch Lightroom Classic pointed at the import folder."""
    import subprocess, sys
    if lightroom_path and Path(lightroom_path).exists():
        subprocess.Popen([lightroom_path, str(folder)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-a", "Adobe Lightroom Classic", str(folder)])
    elif sys.platform == "win32":
        # Try common install locations
        candidates = [
            r"C:\Program Files\Adobe\Adobe Lightroom Classic\Lightroom.exe",
            r"C:\Program Files (x86)\Adobe\Adobe Lightroom Classic\Lightroom.exe",
        ]
        for c in candidates:
            if Path(c).exists():
                subprocess.Popen([c, str(folder)])
                return
        # Fall back to shell open
        import os
        os.startfile(str(folder))
