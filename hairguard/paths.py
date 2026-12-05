"""Local data, resource, and model path resolution for HairGuard."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "HairGuard"

HAND_LANDMARKER_FILENAME = "hand_landmarker.task"
HAIR_SEGMENTER_FILENAME = "selfie_multiclass_256x256.tflite"


def app_data_dir() -> Path:
    """Return the persistent user data directory (%LOCALAPPDATA%\\HairGuard on Windows)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def events_file_path() -> Path:
    return app_data_dir() / "events.jsonl"


def settings_file_path() -> Path:
    return app_data_dir() / "settings.json"


def screenshots_dir() -> Path:
    path = app_data_dir() / "Screenshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


def bundle_root() -> Path:
    """Return the application root directory (supports both source checkout and PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return bundle_root().joinpath("resources", *parts)


def locate_model(filename: str) -> Path | None:
    """Locate a MediaPipe model file in bundled models/, repo models/, or user data dir."""
    candidates = [
        bundle_root() / "models" / filename,
        Path.cwd() / "models" / filename,
        app_data_dir() / "models" / filename,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
