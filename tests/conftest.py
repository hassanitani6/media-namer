"""Synthetic test images only: solid colours with made-up dates. Never commit real photos."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image


def make_jpeg(path: Path, date: str | None = None, gps: bool = False, size=(64, 48)) -> Path:
    im = Image.new("RGB", size, (120, 80, 40))
    exif = Image.Exif()
    if date:
        exif[306] = date
    if gps:
        exif[0x8825] = {1: "N", 2: (0.0, 0.0, 0.0), 3: "E", 4: (0.0, 0.0, 0.0)}  # neutral fake coordinates
        exif[0x010F] = "ExampleCam"  # camera make
    im.save(path, quality=90, exif=exif)
    return path


def set_mtime(path: Path, when: datetime) -> None:
    stamp = when.timestamp()
    os.utime(path, (stamp, stamp))


class FakeClient:
    """Stands in for anthropic.Anthropic: records each request and replies with the next canned answer."""

    def __init__(self, replies=None, error: Exception | None = None):
        self.replies = list(replies or [])
        self.error = error
        self.requests: list[dict] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **req):
        self.requests.append(req)
        if self.error:
            raise self.error
        text = self.replies.pop(0) if self.replies else "a-thing"
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


@pytest.fixture
def photos(tmp_path):
    d = tmp_path / "pics"
    d.mkdir()
    make_jpeg(d / "IMG_0001.JPG", "2024:06:01 10:15:00")
    make_jpeg(d / "IMG_0002.JPG", "2024:06:01 10:16:30")
    return d
