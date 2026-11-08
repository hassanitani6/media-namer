"""Where new names come from: the photo's own date (offline), or a short description from Claude (--ai).

What --ai sends: one downscaled JPEG per file (at most 1024 pixels on the long side, re-encoded so the original's
EXIF/GPS metadata is dropped), the fixed prompt below, and your --hint text if you gave one. For a video, a single
frame chosen by ffmpeg is sent instead. File names, folder names and metadata are never sent.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from io import BytesIO
from pathlib import Path

from .naming import date_slug, slugify
from .scan import VIDEO_TYPES

DEFAULT_MODEL = "claude-haiku-5-5"
THUMB_SIDE = 1024
FFMPEG_TIMEOUT = 120

PROMPT = (
    "Describe the main subject of this image in 3-6 words, lowercase, hyphen-separated, no punctuation. "
    "Be as specific as you can about what is visible (species, object, action, place feature). "
    "Reply with ONLY the hyphenated words. "
    "Examples: golden-retriever-on-beach, red-bicycle-brick-wall, child-blowing-birthday-candles"
)


class NamerError(Exception):
    """A problem that stops one file from being named; the file is skipped and left as it is."""


class SetupError(Exception):
    """A problem that stops the whole run (missing key, missing package, missing ffmpeg, refused key, quota)."""


try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # HEIC support is optional; without it, HEIC files fall back to their file date
    pass


def _exif_date(path: Path) -> datetime | None:
    from PIL import Image

    try:
        with Image.open(path) as im:
            exif = im.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal, then DateTime
    except Exception:  # unreadable or not an image Pillow knows: use the file date instead
        return None
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip().rstrip("\x00"), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def offline_name(path: Path) -> str:
    """When the photo was taken (from its EXIF data), or else when the file was last modified."""
    when = None if path.suffix.lower() in VIDEO_TYPES else _exif_date(path)
    return date_slug(when or datetime.fromtimestamp(path.stat().st_mtime))


def thumbnail_jpeg(path: Path) -> bytes:
    """A small JPEG made from the picture's pixels alone. The image is rebuilt from raw pixel data before saving, so
    nothing travels with it: no EXIF/GPS, XMP, ICC profile, JPEG comment or PNG text."""
    from PIL import Image, ImageOps

    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)  # turn it upright first, since the orientation tag is dropped
            im.thumbnail((THUMB_SIDE, THUMB_SIDE))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            clean = Image.frombytes(im.mode, im.size, im.tobytes())
        buf = BytesIO()
        clean.save(buf, format="JPEG", quality=85)
    except Exception as e:  # a corrupt or unsupported image is skipped with a short reason
        raise NamerError(f"couldn't read the image ({type(e).__name__})") from None
    return buf.getvalue()


def video_frame_jpeg(path: Path) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SetupError("naming videos with --ai needs ffmpeg (https://ffmpeg.org/download.html)")
    with tempfile.TemporaryDirectory() as tmp:
        frame = Path(tmp) / "frame.jpg"
        cmd = [ffmpeg, "-nostdin", "-loglevel", "error", "-i", str(path), "-vf",
               f"thumbnail,scale='min({THUMB_SIDE},iw)':-2", "-frames:v", "1", "-map_metadata", "-1",
               "-fflags", "+bitexact", "-flags:v", "+bitexact", str(frame)]
        try:
            subprocess.run(cmd, capture_output=True, check=True, timeout=FFMPEG_TIMEOUT)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise NamerError("ffmpeg couldn't read a frame from the video") from None
        if not frame.is_file():
            raise NamerError("ffmpeg produced no frame")
        return thumbnail_jpeg(frame)


class ClaudeNamer:
    """Asks Claude for a short description of each image. The API key is read from ANTHROPIC_API_KEY only."""

    def __init__(self, model: str = DEFAULT_MODEL, hint: str | None = None, client=None):
        self.model, self.hint = model, hint
        if client is None:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise SetupError("--ai needs the ANTHROPIC_API_KEY environment variable (see the README)")
            try:
                import anthropic
            except ImportError:
                raise SetupError("--ai needs the optional AI package: install media-namer[ai]") from None
            client = anthropic.Anthropic(timeout=60, max_retries=2)
        self.client = client

    def prompt(self) -> str:
        return PROMPT + (f"\nContext from the user: {self.hint}" if self.hint else "")

    def request(self, path: Path) -> dict:
        jpeg = video_frame_jpeg(path) if path.suffix.lower() in VIDEO_TYPES else thumbnail_jpeg(path)
        return {
            "model": self.model,
            "max_tokens": 64,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.standard_b64encode(jpeg).decode("ascii")}},
                {"type": "text", "text": self.prompt()},
            ]}],
        }

    def __call__(self, path: Path) -> str:
        req = self.request(path)
        try:
            response = self.client.messages.create(**req)
            text = "".join(getattr(b, "text", "") for b in response.content)
        except Exception as e:  # the message never includes the key or the service's reply text
            code = getattr(e, "status_code", None)
            if code in (401, 403):
                raise SetupError(f"stopped: the AI service refused the API key (HTTP {code}); "
                                 "check ANTHROPIC_API_KEY") from None
            if code == 429:
                raise SetupError("stopped: the AI service's rate limit or quota was reached (HTTP 429), even after "
                                 "retrying; try again later or use --limit") from None
            raise NamerError(f"the AI request failed ({type(e).__name__})") from None
        return slugify(text)
