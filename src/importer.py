"""
Core import pipeline: folder creation, file copy, checksum verification, XMP writing.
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
    source_folder: Path
    destination_root: Path
    label: str
    shoot_type: str = ""
    photographer_name: str = ""
    copyright_template: str = "© {year} {name}"
    extra_keywords: list[str] = field(default_factory=list)
    date_override: Optional[datetime] = None
    open_in_lightroom: bool = False
    lightroom_path: str = ""
    # Per-day labels from multi-date dialog: {"2026-05-18": "Ceremony", ...}
    # Files whose date is not in this dict fall back to `label`.
    date_labels: dict[str, str] = field(default_factory=dict)


@dataclass
class FileResult:
    source: Path
    destination: Optional[Path] = None
    xmp_path: Optional[Path] = None
    skipped: bool = False
    verified: bool = False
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


ProgressCallback = Callable[[int, int, str], None]


def build_destination_folder(root: Path, capture_date: datetime, label: str) -> Path:
    year_str = capture_date.strftime("%Y")
    date_str = capture_date.strftime("%Y-%m-%d")
    folder_name = f"{date_str}_{label}" if label else date_str
    return root / year_str / folder_name


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _already_copied(src: Path, dest: Path) -> bool:
    if not dest.exists():
        return False
    return src.stat().st_size == dest.stat().st_size


def _get_date_for_file(path: Path, session: ImportSession) -> datetime:
    if session.date_override:
        return session.date_override
    return meta.get_capture_datetime(path)


def _label_for_date(session: ImportSession, dt: datetime) -> str:
    """Return per-day label if set, otherwise the session fallback label."""
    date_key = dt.strftime("%Y-%m-%d")
    return session.date_labels.get(date_key) or session.label


def run_import(
    session: ImportSession,
    file_results: list[FileResult],
    progress: Optional[ProgressCallback] = None,
) -> ImportResult:
    total = len(file_results)
    first_date = _get_date_for_file(file_results[0].source, session) if file_results else datetime.now()
    primary_dest = build_destination_folder(
        session.destination_root, first_date, _label_for_date(session, first_date)
    )
    result = ImportResult(session=session, destination_folder=primary_dest, files=file_results)

    for i, fr in enumerate(file_results):
        filename = fr.source.name
        if progress:
            progress(i, total, filename)
        try:
            capture_dt = _get_date_for_file(fr.source, session)
            label = _label_for_date(session, capture_dt)
            dest_folder = build_destination_folder(session.destination_root, capture_dt, label)
            dest_folder.mkdir(parents=True, exist_ok=True)
            dest_path = dest_folder / filename

            if _already_copied(fr.source, dest_path):
                fr.skipped = True
                fr.destination = dest_path
                continue

            shutil.copy2(fr.source, dest_path)

            if _sha256(fr.source) == _sha256(dest_path):
                fr.verified = True
            else:
                dest_path.unlink(missing_ok=True)
                fr.error = "Checksum mismatch — file removed from destination"
                continue

            fr.destination = dest_path

            exif = meta.read_exif(fr.source)
            camera = meta.get_camera_model(exif)
            xmp_data = build_xmp_from_session(
                capture_date=capture_dt,
                label=label,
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
    files: list[Path] = []
    for p in sorted(folder.rglob("*")):
        if p.is_file() and meta.is_supported(p):
            files.append(p)
    return files


def open_in_lightroom(folder: Path, lightroom_path: str) -> None:
    import subprocess, sys
    if lightroom_path and Path(lightroom_path).exists():
        subprocess.Popen([lightroom_path, str(folder)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-a", "Adobe Lightroom Classic", str(folder)])
    elif sys.platform == "win32":
        candidates = [
            r"C:\Program Files\Adobe\Adobe Lightroom Classic\Lightroom.exe",
            r"C:\Program Files (x86)\Adobe\Adobe Lightroom Classic\Lightroom.exe",
        ]
        for c in candidates:
            if Path(c).exists():
                subprocess.Popen([c, str(folder)])
                return
        import os
        os.startfile(str(folder))
