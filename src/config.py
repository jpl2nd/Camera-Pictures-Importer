"""
Persistent application settings, stored as JSON next to the executable.
"""

import json
import os
from pathlib import Path
from typing import Any

# Settings file lives in the user's app-data directory so it survives updates
_SETTINGS_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "CameraImporter"
SETTINGS_PATH = _SETTINGS_DIR / "settings.json"

DEFAULTS: dict[str, Any] = {
    "default_destination": "",          # Root folder where date-folders are created
    "photographer_name": "",
    "copyright_template": "© {year} {name}",
    "default_keywords": [],             # Always-applied keywords (e.g. ["RAW", "Unedited"])
    "profiles": {},                     # Named profiles: {name: {keywords, copyright, ...}}
    "last_source": "",                  # Remember last used source folder
    "last_label": "",                   # Remember last session label
    "burst_gap_seconds": 2.0,           # Max gap between shots to be considered a burst
    "sharpness_reject_threshold": 50.0, # Laplacian variance below this → reject candidate
    "sharpness_pick_threshold": 200.0,  # Above this → high-confidence pick
    "open_lightroom_on_import": False,
    "lightroom_executable": "",         # Path to Lightroom Classic executable
}


def load() -> dict[str, Any]:
    """Load settings from disk, filling in any missing keys with defaults."""
    _SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    if not SETTINGS_PATH.exists():
        return dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            stored = json.load(f)
        # Merge: stored values win, but new default keys are added
        merged = dict(DEFAULTS)
        merged.update(stored)
        return merged
    except (json.JSONDecodeError, OSError):
        return dict(DEFAULTS)


def save(settings: dict[str, Any]) -> None:
    """Persist settings to disk."""
    _SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)


def get(key: str, settings: dict[str, Any] | None = None) -> Any:
    """Convenience: get a single setting value."""
    if settings is None:
        settings = load()
    return settings.get(key, DEFAULTS.get(key))
