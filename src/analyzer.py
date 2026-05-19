"""
Image analysis: sharpness scoring and burst grouping.

All analysis runs on the embedded JPEG preview, not the full RAW —
so it stays fast (typically < 0.2s per file) regardless of camera resolution.

Sharpness: Laplacian variance. High variance = sharp edges = in-focus.
Burst detection: shots within burst_gap_seconds of each other form a group.
  Within each group the sharpest frame is the pick; the rest are candidates for rejection.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional, Callable

import cv2
import numpy as np

from . import metadata as meta
from .importer import FileResult
from .xmp import ColorLabel


@dataclass
class AnalysisConfig:
    burst_gap_seconds: float = 2.0
    reject_threshold: float = 50.0   # Laplacian variance below this → reject candidate
    pick_threshold: float = 200.0    # Above this → high-confidence pick


ProgressCallback = Callable[[int, int, str], None]


# ─── Sharpness ──────────────────────────────────────────────────────────────

def laplacian_variance(gray_image: np.ndarray) -> float:
    """
    Compute the variance of the Laplacian — the standard fast sharpness metric.
    Higher = sharper. Typical ranges:
      <50  : probably blurry / motion blur
      50-200: acceptable
      >200 : sharp
    """
    lap = cv2.Laplacian(gray_image, cv2.CV_64F)
    return float(lap.var())


def score_sharpness(path: Path) -> float:
    """
    Extract the embedded preview and return a sharpness score.
    Returns 0.0 if the image can't be read.
    """
    img = meta.extract_preview_jpeg(path, max_size=800)
    if img is None:
        return 0.0
    arr = np.array(img)  # already grayscale from extract_preview_jpeg
    return laplacian_variance(arr)


# ─── Burst grouping ─────────────────────────────────────────────────────────

@dataclass
class BurstGroup:
    group_id: int
    files: list[Path] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    timestamps: list[datetime] = field(default_factory=list)

    @property
    def pick_index(self) -> int:
        """Index of the sharpest file in this group."""
        return int(np.argmax(self.scores)) if self.scores else 0

    @property
    def pick_file(self) -> Optional[Path]:
        return self.files[self.pick_index] if self.files else None

    def is_burst(self) -> bool:
        """A group of 1 is not a burst — it's just a single shot."""
        return len(self.files) > 1


def group_bursts(
    files: list[Path],
    timestamps: list[datetime],
    gap_seconds: float,
) -> list[BurstGroup]:
    """
    Group files into bursts based on timestamp proximity.
    Files must be sorted chronologically (they usually are — cameras name sequentially).
    """
    if not files:
        return []

    groups: list[BurstGroup] = []
    current = BurstGroup(group_id=0, files=[files[0]], timestamps=[timestamps[0]])

    for i in range(1, len(files)):
        dt = (timestamps[i] - timestamps[i - 1]).total_seconds()
        if dt <= gap_seconds:
            current.files.append(files[i])
            current.timestamps.append(timestamps[i])
        else:
            groups.append(current)
            current = BurstGroup(
                group_id=len(groups),
                files=[files[i]],
                timestamps=[timestamps[i]],
            )

    groups.append(current)
    return groups


# ─── Full analysis pipeline ──────────────────────────────────────────────────

def analyze_files(
    files: list[Path],
    config: AnalysisConfig,
    progress: Optional[ProgressCallback] = None,
) -> list[FileResult]:
    """
    Run sharpness scoring and burst grouping on a list of image files.
    Returns a list of FileResult objects with rating/label/burst info populated.
    Ready to hand directly to importer.run_import().

    progress(current, total, filename) is called for each file.
    """
    total = len(files)
    results: dict[Path, FileResult] = {}
    timestamps: list[datetime] = []

    # ── Pass 1: read timestamps and score sharpness ──────────────────────────
    for i, path in enumerate(files):
        if progress:
            progress(i, total, path.name)

        score = score_sharpness(path)
        dt = meta.get_capture_datetime(path)
        timestamps.append(dt)

        fr = FileResult(source=path, sharpness_score=score)
        results[path] = fr

    # ── Pass 2: group bursts ────────────────────────────────────────────────
    groups = group_bursts(files, timestamps, config.burst_gap_seconds)

    for group in groups:
        # Score each file in the group (scores collected during pass 1)
        group.scores = [results[f].sharpness_score for f in group.files]
        pick_idx = group.pick_index

        for j, path in enumerate(group.files):
            fr = results[path]
            fr.burst_group = group.group_id if group.is_burst() else None
            fr.is_burst_pick = (j == pick_idx) if group.is_burst() else True

    # ── Pass 3: assign ratings and color labels ─────────────────────────────
    for path, fr in results.items():
        fr.rating, fr.color_label = _classify(fr, config)

    # Return in original file order
    return [results[f] for f in files]


def _classify(fr: FileResult, cfg: AnalysisConfig) -> tuple[int, str]:
    """
    Map analysis results to an XMP rating (1-5) and Lightroom color label.

    Logic:
      - Blurry (below reject threshold) → 1 star, Red label
      - Burst non-pick → 2 stars, no label
      - Burst pick, sharp → 4 stars, Green label
      - Single shot, sharp → 3 stars, no label
      - Very sharp single shot → 4 stars, Green
    """
    score = fr.sharpness_score

    # Definite technical reject
    if score < cfg.reject_threshold:
        return 1, ColorLabel.RED

    # Non-pick in a burst
    if fr.burst_group is not None and not fr.is_burst_pick:
        return 2, ColorLabel.NONE

    # Best of burst or single shot
    if score >= cfg.pick_threshold:
        label = ColorLabel.GREEN if fr.is_burst_pick and fr.burst_group is not None else ColorLabel.NONE
        return 4, label

    # Acceptable single shot or burst pick
    return 3, ColorLabel.NONE


# ─── Summary helpers ─────────────────────────────────────────────────────────

@dataclass
class AnalysisSummary:
    total: int = 0
    sharp_picks: int = 0       # rating >= 3
    burst_non_picks: int = 0   # rating == 2
    rejects: int = 0           # rating == 1
    burst_groups: int = 0

    def describe(self) -> str:
        lines = [
            f"  Total files:      {self.total}",
            f"  Picks (≥3★):     {self.sharp_picks}",
            f"  Burst duplicates: {self.burst_non_picks}",
            f"  Reject candidates:{self.rejects}",
            f"  Burst groups:     {self.burst_groups}",
        ]
        return "\n".join(lines)


def summarize(results: list[FileResult]) -> AnalysisSummary:
    s = AnalysisSummary(total=len(results))
    seen_groups: set[int] = set()
    for fr in results:
        if fr.rating >= 3:
            s.sharp_picks += 1
        elif fr.rating == 2:
            s.burst_non_picks += 1
        elif fr.rating == 1:
            s.rejects += 1
        if fr.burst_group is not None:
            seen_groups.add(fr.burst_group)
    s.burst_groups = len(seen_groups)
    return s
