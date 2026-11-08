import os

import pytest

from conftest import make_jpeg
from media_namer.scan import find_media


def test_finds_media_only_and_skips_hidden(tmp_path):
    make_jpeg(tmp_path / "a.jpg")
    make_jpeg(tmp_path / ".hidden.jpg")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    (tmp_path / "clip.MOV").write_bytes(b"\0")
    assert [p.name for p in find_media(tmp_path)] == ["a.jpg", "clip.MOV"]


def test_recursive_only_when_asked(tmp_path):
    (tmp_path / "sub").mkdir()
    make_jpeg(tmp_path / "sub" / "b.jpg")
    make_jpeg(tmp_path / "a.jpg")
    assert [p.name for p in find_media(tmp_path)] == ["a.jpg"]
    assert [p.name for p in find_media(tmp_path, recursive=True)] == ["a.jpg", "b.jpg"]


@pytest.mark.skipif(os.name == "nt", reason="creating symlinks needs extra rights on Windows")
def test_symlinks_are_never_followed_out_of_the_folder(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    make_jpeg(outside / "private.jpg")
    inside = tmp_path / "inside"
    inside.mkdir()
    make_jpeg(inside / "mine.jpg")
    (inside / "link.jpg").symlink_to(outside / "private.jpg")
    (inside / "linkdir").symlink_to(outside, target_is_directory=True)
    (inside / "alias.jpg").symlink_to(inside / "mine.jpg")  # a link to a file inside: renaming it would be pointless
    found = find_media(inside, recursive=True)
    assert [p.name for p in found] == ["mine.jpg"]
