"""Turning descriptions and dates into safe, unique file names."""

from __future__ import annotations

import re
from datetime import datetime

MAX_SLUG = 80
# Names Windows reserves for devices, with or without an extension ("con.jpg" is reserved too).
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])$", re.IGNORECASE)


def slugify(text: str) -> str:
    """Lowercase words joined by hyphens, letters and digits only. Underscores count as word gaps."""
    text = text.lower().strip().strip('"').strip("'")
    text = re.sub(r"[^a-z0-9\s_-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    text = text.strip("-")
    if len(text) > MAX_SLUG:
        cut = text[:MAX_SLUG]
        text = cut.rsplit("-", 1)[0] if "-" in cut else cut
    return text


def date_slug(when: datetime) -> str:
    return when.strftime("%Y-%m-%d_%H-%M-%S")


def reserved_on_windows(stem: str) -> bool:
    """Windows ignores trailing dots and spaces and everything after the first dot when matching device names."""
    return bool(_RESERVED.match(stem.rstrip(" .").split(".")[0].rstrip(" ")))


def safe_stem(slug: str) -> str:
    slug = slug or "unnamed"
    return f"{slug}-file" if reserved_on_windows(slug) else slug


def unique_name(stem: str, ext: str, taken: set[str]) -> str:
    """stem+ext, or stem_2+ext, stem_3+ext ... whichever is free. `taken` holds casefolded names, because macOS and
    Windows treat names that differ only in letter case as the same file."""
    name, n = f"{stem}{ext}", 2
    while name.casefold() in taken:
        name, n = f"{stem}_{n}{ext}", n + 1
    return name
