"""Finding photos and videos inside one folder, without ever leaving it."""

from __future__ import annotations

import os
from pathlib import Path

PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff"}
VIDEO_TYPES = {".mp4", ".mov", ".m4v", ".avi", ".mkv"}
MEDIA_TYPES = PHOTO_TYPES | VIDEO_TYPES


def within(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def find_media(folder: Path, recursive: bool = False) -> list[Path]:
    """Media files in folder (and sub-folders with recursive), sorted. Symbolic links are skipped entirely, both
    files and folders, so nothing outside the chosen folder is ever renamed. Hidden files are skipped too."""
    found: list[Path] = []
    for root, dirs, files in os.walk(folder, followlinks=False):
        root_path = Path(root)
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))  # followlinks=False: linked folders aren't entered
        for name in files:
            p = root_path / name
            if name.startswith(".") or p.is_symlink() or p.suffix.lower() not in MEDIA_TYPES:
                continue
            if p.is_file() and within(p, folder):
                found.append(p)
        if not recursive:
            break
    return sorted(found)
