"""Settings dialog — default folder, photographer profile, thresholds."""

from __future__ import annotations
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QDoubleSpinBox, QVBoxLayout, QCheckBox,
)
from PySide6.QtCore import Qt


class SettingsDialog(QDialog):
    def __init__(self, settings: dict[str, Any], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(480)
        self._settings = dict(settings)
        self._build_ui()
        self._populate()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # ── Destination ──────────────────────────────────────────────────────
        dest_group = QGroupBox("Default Import Destination")
        dest_form = QFormLayout(dest_group)

        self._dest_edit = QLineEdit()
        self._dest_edit.setPlaceholderText("e.g. D:\\Photos  or  /Volumes/Photos")
        dest_btn = QPushButton("Browse…")
        dest_btn.setFixedWidth(80)
        dest_btn.clicked.connect(self._browse_dest)

        dest_row = QHBoxLayout()
        dest_row.addWidget(self._dest_edit)
        dest_row.addWidget(dest_btn)
        dest_form.addRow("Folder:", dest_row)
        layout.addWidget(dest_group)

        # ── Photographer profile ─────────────────────────────────────────────
        photo_group = QGroupBox("Photographer Profile")
        photo_form = QFormLayout(photo_group)

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Your Name")
        photo_form.addRow("Name:", self._name_edit)

        self._copyright_edit = QLineEdit()
        self._copyright_edit.setPlaceholderText("© {year} {name}")
        photo_form.addRow("Copyright template:", self._copyright_edit)

        self._keywords_edit = QLineEdit()
        self._keywords_edit.setPlaceholderText("RAW, Unedited  (comma-separated)")
        photo_form.addRow("Default keywords:", self._keywords_edit)

        layout.addWidget(photo_group)

        # ── Analysis thresholds ──────────────────────────────────────────────
        analysis_group = QGroupBox("Analysis Thresholds")
        analysis_form = QFormLayout(analysis_group)

        self._burst_gap = QDoubleSpinBox()
        self._burst_gap.setRange(0.5, 10.0)
        self._burst_gap.setSingleStep(0.5)
        self._burst_gap.setSuffix(" s")
        self._burst_gap.setToolTip("Shots taken within this window are treated as a burst sequence")
        analysis_form.addRow("Burst gap:", self._burst_gap)

        self._reject_thresh = QDoubleSpinBox()
        self._reject_thresh.setRange(0, 500)
        self._reject_thresh.setSingleStep(10)
        self._reject_thresh.setToolTip("Sharpness score below this → flagged as reject (1★ Red)")
        analysis_form.addRow("Reject threshold:", self._reject_thresh)

        self._pick_thresh = QDoubleSpinBox()
        self._pick_thresh.setRange(0, 1000)
        self._pick_thresh.setSingleStep(25)
        self._pick_thresh.setToolTip("Sharpness score above this → flagged as pick (4★ Green)")
        analysis_form.addRow("Pick threshold:", self._pick_thresh)

        layout.addWidget(analysis_group)

        # ── Import behaviour ─────────────────────────────────────────────────
        import_group = QGroupBox("Import Behaviour")
        import_form = QFormLayout(import_group)

        self._detect_dates = QCheckBox(
            "Detect distinct shooting dates and prompt to name each day"
        )
        self._detect_dates.setToolTip(
            "When enabled, a dialog appears before import showing each shooting date "
            "with a thumbnail so you can give each day its own folder name."
        )
        import_form.addRow(self._detect_dates)
        layout.addWidget(import_group)

        # ── Lightroom ────────────────────────────────────────────────────────
        lr_group = QGroupBox("Lightroom")
        lr_form = QFormLayout(lr_group)

        self._lr_auto = QCheckBox("Open Lightroom after import")
        lr_form.addRow(self._lr_auto)

        self._lr_path = QLineEdit()
        self._lr_path.setPlaceholderText("Leave blank to auto-detect")
        lr_btn = QPushButton("Browse…")
        lr_btn.setFixedWidth(80)
        lr_btn.clicked.connect(self._browse_lr)
        lr_row = QHBoxLayout()
        lr_row.addWidget(self._lr_path)
        lr_row.addWidget(lr_btn)
        lr_form.addRow("Executable:", lr_row)

        layout.addWidget(lr_group)

        # ── Buttons ──────────────────────────────────────────────────────────
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _populate(self):
        s = self._settings
        self._dest_edit.setText(s.get("default_destination", ""))
        self._name_edit.setText(s.get("photographer_name", ""))
        self._copyright_edit.setText(s.get("copyright_template", "© {year} {name}"))
        self._keywords_edit.setText(", ".join(s.get("default_keywords", [])))
        self._burst_gap.setValue(s.get("burst_gap_seconds", 2.0))
        self._reject_thresh.setValue(s.get("sharpness_reject_threshold", 50.0))
        self._pick_thresh.setValue(s.get("sharpness_pick_threshold", 200.0))
        self._detect_dates.setChecked(s.get("detect_distinct_dates", False))
        self._lr_auto.setChecked(s.get("open_lightroom_on_import", False))
        self._lr_path.setText(s.get("lightroom_executable", ""))

    def _browse_dest(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Default Destination")
        if folder:
            self._dest_edit.setText(folder)

    def _browse_lr(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Lightroom Executable")
        if path:
            self._lr_path.setText(path)

    def _save(self):
        kw_raw = self._keywords_edit.text()
        keywords = [k.strip() for k in kw_raw.split(",") if k.strip()]

        self._settings.update({
            "detect_distinct_dates": self._detect_dates.isChecked(),
            "default_destination": self._dest_edit.text().strip(),
            "photographer_name": self._name_edit.text().strip(),
            "copyright_template": self._copyright_edit.text().strip() or "© {year} {name}",
            "default_keywords": keywords,
            "burst_gap_seconds": self._burst_gap.value(),
            "sharpness_reject_threshold": self._reject_thresh.value(),
            "sharpness_pick_threshold": self._pick_thresh.value(),
            "open_lightroom_on_import": self._lr_auto.isChecked(),
            "lightroom_executable": self._lr_path.text().strip(),
        })
        self.accept()

    def result_settings(self) -> dict[str, Any]:
        return self._settings
