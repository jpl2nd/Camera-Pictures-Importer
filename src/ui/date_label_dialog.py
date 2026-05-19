"""
Multi-day naming dialog.

Shows one row per distinct shooting date found in the source folder:
  [thumbnail]  [date + photo count]  [name input]

The user gives each day a descriptive name (e.g. "RehearsalDinner", "Ceremony").
Each day's folder will be: YYYY/YYYY-MM-DD_Name
"""

from __future__ import annotations

import io
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPixmap, QColor, QPainter, QFont
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .. import metadata as meta

# Thumbnail display size in the dialog
THUMB_W, THUMB_H = 120, 80


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _pil_to_pixmap(img) -> QPixmap:
    """Convert a PIL Image (any mode) to QPixmap."""
    rgb = img.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=75)
    px = QPixmap()
    px.loadFromData(buf.getvalue())
    return px


def _placeholder_pixmap(w: int, h: int) -> QPixmap:
    """Gray placeholder when no preview could be extracted."""
    px = QPixmap(w, h)
    px.fill(QColor("#c8c8c8"))
    painter = QPainter(px)
    painter.setPen(QColor("#888888"))
    font = QFont()
    font.setPointSize(8)
    painter.setFont(font)
    painter.drawText(px.rect(), Qt.AlignCenter, "No preview")
    painter.end()
    return px


def _date_display(date_str: str) -> str:
    """'2026-05-18' → 'Monday, May 18 2026'"""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        return dt.strftime("%A, %B %-d %Y") if hasattr(dt, 'strftime') else date_str
    except ValueError:
        return date_str


def scan_dates(files: list[Path]) -> list[tuple[str, int, Path]]:
    """
    Group files by shooting date, return sorted list of:
      (date_str "YYYY-MM-DD", file_count, representative_file)
    The representative file is the sharpest-looking one we can quickly pick
    (we just use the middle file of the day — thumbnail loading happens in the dialog).
    """
    groups: dict[str, list[Path]] = defaultdict(list)
    for f in files:
        dt = meta.get_capture_datetime(f)
        key = dt.strftime("%Y-%m-%d")
        groups[key].append(f)

    result = []
    for date_str in sorted(groups.keys()):
        day_files = groups[date_str]
        # Pick the file from the middle of the day as representative
        rep = day_files[len(day_files) // 2]
        result.append((date_str, len(day_files), rep))
    return result


def _load_thumbnail(rep_file: Path) -> QPixmap:
    """Extract preview from rep_file and return a THUMB_W×THUMB_H QPixmap."""
    try:
        img = meta.extract_preview_jpeg(rep_file, max_size=max(THUMB_W, THUMB_H) * 2)
        if img is not None:
            px = _pil_to_pixmap(img)
            return px.scaled(THUMB_W, THUMB_H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    except Exception:
        pass
    return _placeholder_pixmap(THUMB_W, THUMB_H)


# ─── Dialog ──────────────────────────────────────────────────────────────────

class DateLabelDialog(QDialog):
    """
    Modal dialog that lets the user name each distinct shooting date.

    Call result_labels() after exec() returns Accepted to get:
      {"2026-05-18": "RehearsalDinner", "2026-05-19": "Ceremony", ...}
    """

    def __init__(
        self,
        date_info: list[tuple[str, int, Path]],
        default_label: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Name Each Shooting Day")
        self.setMinimumWidth(560)
        self._date_info = date_info         # [(date_str, count, rep_file)]
        self._default_label = default_label
        self._name_edits: dict[str, QLineEdit] = {}
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        # Header
        header = QLabel(
            f"<b>{len(self._date_info)} shooting day{'s' if len(self._date_info) != 1 else ''} detected.</b><br>"
            "Give each day a name — it becomes part of the folder name."
        )
        header.setWordWrap(True)
        root.addWidget(header)

        # Scrollable rows
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        container = QWidget()
        rows_layout = QVBoxLayout(container)
        rows_layout.setSpacing(8)
        rows_layout.setContentsMargins(0, 0, 8, 0)

        for date_str, count, rep_file in self._date_info:
            row = self._make_row(date_str, count, rep_file)
            rows_layout.addWidget(row)

        rows_layout.addStretch()
        scroll.setWidget(container)

        # Set a comfortable max height (5 rows visible without scrolling)
        row_height = THUMB_H + 16
        scroll.setMinimumHeight(min(len(self._date_info), 5) * row_height + 16)
        root.addWidget(scroll)

        # Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _make_row(self, date_str: str, count: int, rep_file: Path) -> QFrame:
        frame = QFrame()
        frame.setFrameShape(QFrame.StyledPanel)
        frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        row = QHBoxLayout(frame)
        row.setContentsMargins(8, 8, 8, 8)
        row.setSpacing(12)

        # Thumbnail
        thumb_label = QLabel()
        thumb_label.setFixedSize(THUMB_W, THUMB_H)
        thumb_label.setAlignment(Qt.AlignCenter)
        thumb_label.setPixmap(_load_thumbnail(rep_file))
        thumb_label.setStyleSheet("border: 1px solid #bbb; background: #f0f0f0;")
        row.addWidget(thumb_label)

        # Date + count info
        info = QVBoxLayout()
        info.setSpacing(2)
        date_lbl = QLabel(f"<b>{_date_display(date_str)}</b>")
        count_lbl = QLabel(f"{count} photo{'s' if count != 1 else ''}")
        count_lbl.setStyleSheet("color: #666; font-size: 11px;")
        info.addWidget(date_lbl)
        info.addWidget(count_lbl)
        info.addStretch()
        row.addLayout(info)

        # Name input
        name_edit = QLineEdit()
        name_edit.setPlaceholderText("Day name (e.g. Ceremony)")
        name_edit.setMinimumWidth(180)
        if self._default_label:
            name_edit.setText(self._default_label)
        name_edit.setToolTip(f"Folder will be: {date_str}_<name>")
        row.addWidget(name_edit)

        self._name_edits[date_str] = name_edit
        return frame

    def result_labels(self) -> dict[str, str]:
        """
        Return {date_str: name} for dates that have a non-empty name.
        Dates with blank names fall back to the session label in importer.py.
        """
        return {
            date_str: edit.text().strip()
            for date_str, edit in self._name_edits.items()
            if edit.text().strip()
        }
