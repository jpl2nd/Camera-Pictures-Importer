"""Persistent application settings, stored as JSON in AppData."""

import json
import os
from pathlib import Path
from typing import Any

_SETTINGS_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "CameraImporter"
SETTINGS_PATH = _SETTINGS_DIR / "settings.json"

DEFAULTS: dict[str, Any] = {
    "default_destination": "",
    "photographer_name": "",
    "copyright_template": "© {year} {name}",
    "default_keywords": [],
    "profiles": {},
    "last_source": "",
    "last_label": "",
    "burst_gap_seconds": 2.0,
    "sharpness_reject_threshold": 50.0,
    "sharpness_pick_threshold": 200.0,
    "open_lightroom_on_import": False,
    "lightroom_executable": "",
    "detect_distinct_dates": False,
}


def load() -> dict[str, Any]:
    _SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    if not SETTINGS_PATH.exists():
        return dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            stored = json.load(f)
        merged = dict(DEFAULTS)
        merged.update(stored)
        return merged
    except (json.JSONDecodeError, OSError):
        return dict(DEFAULTS)


def save(settings: dict[str, Any]) -> None:
    _SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)


def get(key: str, settings: dict[str, Any] | None = None) -> Any:
    if settings is None:
        settings = load()
    return settings.get(key, DEFAULTS.get(key))
