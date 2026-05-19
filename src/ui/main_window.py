"""
Main application window.

Layout:
  ┌─────────────────────────────────────────────┐
  │  Source folder      [Browse]                │
  │  Destination        [Browse] (default shown) │
  │  Session label      [__________________]    │
  │  Shoot type         [__________________]    │
  ├─────────────────────────────────────────────┤
  │  [Analyze & Import]        [⚙ Preferences]  │
  ├─────────────────────────────────────────────┤
  │  Progress bar                               │
  │  Status log (scrollable)                    │
  ├─────────────────────────────────────────────┤
  │  [Open in Lightroom]   (shown after import) │
  └─────────────────────────────────────────────┘
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal, QObject
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMenuBar, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .. import config as cfg
from ..analyzer import AnalysisConfig, analyze_files, summarize
from ..importer import ImportSession, FileResult, run_import, scan_source_folder, open_in_lightroom
from .settings_dialog import SettingsDialog
from .date_label_dialog import DateLabelDialog, scan_dates


# ─── Worker thread ───────────────────────────────────────────────────────────

class ImportWorker(QObject):
    progress = Signal(int, int, str)   # current, total, filename
    log = Signal(str)
    finished = Signal(object)          # ImportResult
    error = Signal(str)

    def __init__(self, session: ImportSession, settings: dict):
        super().__init__()
        self.session = session
        self.settings = settings

    def run(self):
        try:
            files = scan_source_folder(self.session.source_folder)
            if not files:
                self.error.emit("No supported image files found in the source folder.")
                return

            total = len(files)
            self.log.emit(f"Found {total} image files. Analysing…")

            analysis_cfg = AnalysisConfig(
                burst_gap_seconds=self.settings.get("burst_gap_seconds", 2.0),
                reject_threshold=self.settings.get("sharpness_reject_threshold", 50.0),
                pick_threshold=self.settings.get("sharpness_pick_threshold", 200.0),
            )

            def on_analysis_progress(current, total, name):
                self.progress.emit(current, total, f"Analysing: {name}")

            file_results = analyze_files(files, analysis_cfg, progress=on_analysis_progress)
            summary = summarize(file_results)
            self.log.emit(f"Analysis complete:\n{summary.describe()}")

            self.log.emit("Copying files…")

            def on_copy_progress(current, total, name):
                self.progress.emit(current, total, f"Copying: {name}")

            result = run_import(self.session, file_results, progress=on_copy_progress)

            self.log.emit(
                f"\nImport complete.\n"
                f"  Copied:  {result.copied}\n"
                f"  Skipped: {result.skipped}\n"
                f"  Errors:  {len(result.errors)}\n"
                f"  Destination: {result.destination_folder}"
            )

            if result.errors:
                for fr in result.errors:
                    self.log.emit(f"  ✗ {fr.source.name}: {fr.error}")

            self.finished.emit(result)

        except Exception as e:
            self.error.emit(f"Unexpected error: {e}")


class ImportThread(QThread):
    def __init__(self, worker: ImportWorker):
        super().__init__()
        self.worker = worker
        self.worker.moveToThread(self)

    def run(self):
        self.worker.run()


# ─── Main window ─────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Camera Importer")
        self.setMinimumSize(580, 520)
        self._settings = cfg.load()
        self._last_result = None
        self._thread: Optional[ImportThread] = None
        self._build_ui()
        self._build_menu()
        self._apply_settings()

    # ── UI construction ──────────────────────────────────────────────────────

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setSpacing(12)
        root.setContentsMargins(16, 16, 16, 16)

        # ── Session config group ─────────────────────────────────────────────
        session_group = QGroupBox("Import Session")
        form = QFormLayout(session_group)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)

        # Source
        src_row = QHBoxLayout()
        self._src_edit = QLineEdit()
        self._src_edit.setPlaceholderText("Select the folder to import from…")
        src_btn = QPushButton("Browse…")
        src_btn.setFixedWidth(80)
        src_btn.clicked.connect(self._browse_source)
        src_row.addWidget(self._src_edit)
        src_row.addWidget(src_btn)
        form.addRow("Source folder:", src_row)

        # Destination
        dest_row = QHBoxLayout()
        self._dest_edit = QLineEdit()
        self._dest_edit.setPlaceholderText("Using default from Preferences…")
        dest_btn = QPushButton("Browse…")
        dest_btn.setFixedWidth(80)
        dest_btn.clicked.connect(self._browse_dest)
        dest_row.addWidget(self._dest_edit)
        dest_row.addWidget(dest_btn)
        form.addRow("Destination:", dest_row)

        # Session label
        self._label_edit = QLineEdit()
        self._label_edit.setPlaceholderText("e.g. SmithWedding, JohnPortrait, CorporateEvent")
        form.addRow("Session label:", self._label_edit)

        # Shoot type
        self._type_edit = QLineEdit()
        self._type_edit.setPlaceholderText("e.g. Wedding, Portrait, Event, Landscape")
        form.addRow("Shoot type:", self._type_edit)

        root.addWidget(session_group)

        # ── Action buttons ───────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        self._import_btn = QPushButton("⚡  Analyse && Import")
        self._import_btn.setFixedHeight(36)
        self._import_btn.clicked.connect(self._start_import)

        self._prefs_btn = QPushButton("⚙  Preferences")
        self._prefs_btn.setFixedWidth(120)
        self._prefs_btn.setFixedHeight(36)
        self._prefs_btn.clicked.connect(self._open_prefs)

        btn_row.addWidget(self._import_btn)
        btn_row.addWidget(self._prefs_btn)
        root.addLayout(btn_row)

        # ── Progress ─────────────────────────────────────────────────────────
        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setVisible(False)
        root.addWidget(self._progress)

        self._status_label = QLabel("")
        self._status_label.setAlignment(Qt.AlignLeft)
        root.addWidget(self._status_label)

        # ── Log ──────────────────────────────────────────────────────────────
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(500)
        mono = QFont("Menlo" if sys.platform == "darwin" else "Consolas", 9)
        self._log.setFont(mono)
        self._log.setMinimumHeight(160)
        root.addWidget(self._log)

        # ── Open in Lightroom ─────────────────────────────────────────────────
        self._lr_btn = QPushButton("Open destination in Lightroom →")
        self._lr_btn.setFixedHeight(34)
        self._lr_btn.setVisible(False)
        self._lr_btn.clicked.connect(self._open_lightroom)
        root.addWidget(self._lr_btn)

    def _build_menu(self):
        menu = self.menuBar()
        file_menu = menu.addMenu("File")
        prefs_action = QAction("Preferences…", self)
        prefs_action.triggered.connect(self._open_prefs)
        file_menu.addAction(prefs_action)

        if sys.platform != "darwin":
            quit_action = QAction("Quit", self)
            quit_action.triggered.connect(self.close)
            file_menu.addSeparator()
            file_menu.addAction(quit_action)

    # ── Settings ─────────────────────────────────────────────────────────────

    def _apply_settings(self):
        dest = self._settings.get("default_destination", "")
        if dest:
            self._dest_edit.setPlaceholderText(f"Default: {dest}")
        last_label = self._settings.get("last_label", "")
        if last_label:
            self._label_edit.setText(last_label)

    def _open_prefs(self):
        dlg = SettingsDialog(self._settings, self)
        if dlg.exec():
            self._settings = dlg.result_settings()
            cfg.save(self._settings)
            self._apply_settings()

    # ── Folder browsing ──────────────────────────────────────────────────────

    def _browse_source(self):
        last = self._settings.get("last_source", "")
        folder = QFileDialog.getExistingDirectory(self, "Select Source Folder", last)
        if folder:
            self._src_edit.setText(folder)
            self._settings["last_source"] = folder

    def _browse_dest(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Destination Root")
        if folder:
            self._dest_edit.setText(folder)

    # ── Import ───────────────────────────────────────────────────────────────

    def _start_import(self):
        src = self._src_edit.text().strip()
        if not src or not Path(src).is_dir():
            QMessageBox.warning(self, "No source", "Please select a valid source folder.")
            return

        dest = self._dest_edit.text().strip() or self._settings.get("default_destination", "")
        if not dest:
            QMessageBox.warning(self, "No destination",
                "Please set a destination folder (or configure a default in Preferences).")
            return

        label = self._label_edit.text().strip()
        shoot_type = self._type_edit.text().strip()

        # ── Optional: multi-date detection ──────────────────────────────────
        date_labels: dict[str, str] = {}
        if self._settings.get("detect_distinct_dates", False):
            self._status_label.setText("Scanning for shooting dates…")
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()

            try:
                files = scan_source_folder(Path(src))
                date_info = scan_dates(files)
            except Exception as e:
                QMessageBox.critical(self, "Scan Error", f"Could not scan source folder:\n{e}")
                self._status_label.setText("")
                return

            self._status_label.setText("")

            if len(date_info) > 1:
                dlg = DateLabelDialog(date_info, default_label=label, parent=self)
                if dlg.exec() != QDialog.Accepted:
                    return  # user cancelled
                date_labels = dlg.result_labels()
            # Single date: no dialog needed, use session label as-is

        # ── Build session and start worker ───────────────────────────────────
        session = ImportSession(
            source_folder=Path(src),
            destination_root=Path(dest),
            label=label,
            shoot_type=shoot_type,
            photographer_name=self._settings.get("photographer_name", ""),
            copyright_template=self._settings.get("copyright_template", "© {year} {name}"),
            extra_keywords=self._settings.get("default_keywords", []),
            open_in_lightroom=self._settings.get("open_lightroom_on_import", False),
            lightroom_path=self._settings.get("lightroom_executable", ""),
            date_labels=date_labels,
        )

        self._settings["last_label"] = label
        cfg.save(self._settings)

        self._import_btn.setEnabled(False)
        self._prefs_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._lr_btn.setVisible(False)
        self._log.clear()

        worker = ImportWorker(session, self._settings)
        worker.progress.connect(self._on_progress)
        worker.log.connect(self._on_log)
        worker.finished.connect(self._on_finished)
        worker.error.connect(self._on_error)

        self._thread = ImportThread(worker)
        self._thread.start()

    def _on_progress(self, current: int, total: int, filename: str):
        pct = int(100 * current / total) if total else 0
        self._progress.setValue(pct)
        self._status_label.setText(filename)

    def _on_log(self, message: str):
        self._log.appendPlainText(message)

    def _on_finished(self, result):
        self._last_result = result
        self._import_btn.setEnabled(True)
        self._prefs_btn.setEnabled(True)
        self._progress.setValue(100)
        self._status_label.setText("Import complete.")
        self._lr_btn.setVisible(True)

        if result.session.open_in_lightroom:
            self._open_lightroom()

    def _on_error(self, message: str):
        self._import_btn.setEnabled(True)
        self._prefs_btn.setEnabled(True)
        self._progress.setVisible(False)
        self._status_label.setText("Error.")
        QMessageBox.critical(self, "Import Error", message)

    def _open_lightroom(self):
        if self._last_result is None:
            return
        folder = self._last_result.destination_folder
        lr_path = self._settings.get("lightroom_executable", "")
        try:
            open_in_lightroom(folder, lr_path)
        except Exception as e:
            QMessageBox.warning(self, "Lightroom", f"Could not open Lightroom:\n{e}")
