"""`media-namer demo`: a folder of synthetic sample photos to try the tool on, with nothing personal in them."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

SAMPLES = [  # (file name, colour, date written into the photo's EXIF, or None for "use the file date")
    ("IMG_0001.JPG", (200, 60, 40), "2024:06:01 10:15:00"),
    ("IMG_0002.JPG", (40, 120, 200), "2024:06:01 10:16:30"),
    ("DSC_4410.jpg", (60, 160, 80), "2024:07:14 18:02:11"),
    ("screenshot.png", (230, 230, 230), None),
]
PNG_DATE = datetime(2024, 8, 3, 9, 30, 0)


def make(folder: Path) -> list[Path]:
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    made = []
    for name, colour, when in SAMPLES:
        dest = folder / name
        if dest.exists():
            raise FileExistsError(f"{dest} already exists; choose another -o")
        im = Image.new("RGB", (320, 240), colour)
        if when:
            exif = Image.Exif()
            exif[306] = when  # DateTime
            im.save(dest, quality=90, exif=exif)
        else:
            im.save(dest)
            stamp = PNG_DATE.timestamp()
            os.utime(dest, (stamp, stamp))
        made.append(dest)
    return made
