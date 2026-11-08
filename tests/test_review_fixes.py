"""Regression tests for problems found in independent review. Each failed before its fix."""

import base64
import json
import os
import stat
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from conftest import FakeClient, make_jpeg
from media_namer import cli, namers, rename
from media_namer.cli import main
from media_namer.namers import ClaudeNamer
from media_namer.rename import RenameError, apply, plan, undo


def _visible(folder):
    return sorted(p.name for p in folder.iterdir() if not p.name.startswith("."))


def _poison(folder, slug):
    files = {p.name: {"fp": cli._fingerprint(p), "slug": slug} for p in folder.iterdir() if p.suffix.lower() == ".jpg"}
    data = {"model": namers.DEFAULT_MODEL, "hint": None, "prompt": cli.prompt_version(), "files": files}
    (folder / cli.CACHE_NAME).write_text(json.dumps(data), encoding="utf-8")


# 1. A tampered cache must never move files out of the folder.
@pytest.mark.parametrize("slug", ["../escaped", "..", "/tmp/abs", "sub/dir", "a\\b", "C:\\x"])
def test_poisoned_cache_slugs_cannot_escape(tmp_path, monkeypatch, slug):
    folder = tmp_path / "pics"
    folder.mkdir()
    make_jpeg(folder / "a.jpg")
    _poison(folder, slug)
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=FakeClient(), **kw))
    main([str(folder), "--ai", "--apply"])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pics"]
    for p in folder.rglob("*"):
        assert p.parent == folder


def test_poisoned_cache_slugs_are_cleaned_into_safe_names(tmp_path, monkeypatch):
    folder = tmp_path / "pics"
    folder.mkdir()
    make_jpeg(folder / "a.jpg")
    _poison(folder, "../Escaped Name")
    client = FakeClient()
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=client, **kw))
    assert main([str(folder), "--ai", "--apply"]) == 0
    assert _visible(folder) == ["escaped-name.jpg"] and client.requests == []


def test_plan_refuses_a_destination_outside_the_folder(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    with pytest.raises(RenameError):
        plan({a: "../x"})


# 2. Nothing but pixels may reach the AI provider.
SECRETS = [b"SECRET-COMMENT", b"SECRET-XMP", b"SECRET-ICC", b"SECRET-PNGTEXT", b"ExampleCam"]


def _payload(client):
    return base64.standard_b64decode(client.requests[0]["messages"][0]["content"][0]["source"]["data"])


def test_jpeg_comment_xmp_icc_are_not_sent(tmp_path):
    p = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[0x010F] = "ExampleCam"
    Image.new("RGB", (40, 30), (9, 9, 9)).save(p, comment=b"SECRET-COMMENT", xmp=b"<x>SECRET-XMP</x>",
                                               icc_profile=b"SECRET-ICC" * 20, exif=exif)
    client = FakeClient()
    ClaudeNamer(client=client)(p)
    sent = _payload(client)
    for s in SECRETS:
        assert s not in sent
    with Image.open(BytesIO(sent)) as im:
        assert {k for k in im.info if k not in ("jfif", "jfif_version", "jfif_unit", "jfif_density", "dpi")} == set()


def test_png_text_is_not_sent(tmp_path):
    p = tmp_path / "a.png"
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Comment", "SECRET-PNGTEXT")
    Image.new("RGBA", (40, 30)).save(p, pnginfo=meta)
    client = FakeClient()
    ClaudeNamer(client=client)(p)
    assert b"SECRET-PNGTEXT" not in _payload(client)


def test_ffmpeg_is_asked_for_a_bitexact_metadata_free_frame(tmp_path, monkeypatch):
    v = tmp_path / "c.mp4"
    v.write_bytes(b"\0")
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        make_jpeg(type(v)(cmd[-1]))

    monkeypatch.setattr(namers.shutil, "which", lambda n: "/usr/bin/ffmpeg")
    monkeypatch.setattr(namers.subprocess, "run", fake_run)
    ClaudeNamer(client=FakeClient())(v)
    cmd = seen["cmd"]
    assert cmd[cmd.index("-fflags") + 1] == "+bitexact" and cmd[cmd.index("-flags:v") + 1] == "+bitexact"
    assert cmd[cmd.index("-map_metadata") + 1] == "-1"


# 3. Stop instead of failing on every file.
class Status(Exception):
    def __init__(self, code):
        super().__init__(f"status {code}")
        self.status_code = code


@pytest.mark.parametrize("code", [401, 403, 429])
def test_auth_or_quota_errors_stop_the_run(photos, monkeypatch, capsys, code):
    client = FakeClient(error=Status(code))
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=client, **kw))
    assert main([str(photos), "--ai", "--apply"]) == 2
    assert len(client.requests) == 1
    assert "stopped" in capsys.readouterr().err
    assert _visible(photos) == ["IMG_0001.JPG", "IMG_0002.JPG"]


def test_three_failures_in_a_row_stop_the_run(tmp_path, monkeypatch, capsys):
    for i in range(6):
        make_jpeg(tmp_path / f"p{i}.jpg")
    client = FakeClient(error=RuntimeError("network down"))
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=client, **kw))
    assert main([str(tmp_path), "--ai"]) == 2
    assert len(client.requests) == 3
    assert "in a row" in capsys.readouterr().err


# 4. Sidecars and Live Photos travel with their photo.
def test_sidecars_follow_their_photo(tmp_path):
    a = make_jpeg(tmp_path / "IMG_0001.JPG")
    (tmp_path / "IMG_0001.xmp").write_text("x", encoding="utf-8")
    (tmp_path / "IMG_0001.AAE").write_text("x", encoding="utf-8")
    (tmp_path / "IMG_0001.JPG.xmp").write_text("x", encoding="utf-8")
    steps = plan({a: "cat"})
    assert sorted(s.dst.name for s in steps) == ["cat.aae", "cat.jpg", "cat.jpg.xmp", "cat.xmp"]
    manifest, skipped = apply(steps, tmp_path)
    assert skipped == [] and _visible(tmp_path) == ["cat.aae", "cat.jpg", "cat.jpg.xmp", "cat.xmp"]
    undo(manifest)
    assert _visible(tmp_path) == ["IMG_0001.AAE", "IMG_0001.JPG", "IMG_0001.JPG.xmp", "IMG_0001.xmp"]


def test_live_photo_pair_shares_one_name(tmp_path):
    a = make_jpeg(tmp_path / "IMG_0001.JPG")
    v = tmp_path / "IMG_0001.MOV"
    v.write_bytes(b"\0")
    make_jpeg(tmp_path / "cat.jpg")  # forces a suffix, which must apply to both halves
    steps = plan({a: "cat", v: "something-else"})
    assert sorted(s.dst.name for s in steps) == ["cat_2.jpg", "cat_2.mov"]


def test_live_photo_video_is_not_sent_to_the_ai_separately(tmp_path, monkeypatch):
    make_jpeg(tmp_path / "IMG_0001.JPG")
    (tmp_path / "IMG_0001.MOV").write_bytes(b"\0")
    client = FakeClient(["cat"])
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=client, **kw))
    assert main([str(tmp_path), "--ai", "--apply"]) == 0
    assert len(client.requests) == 1 and _visible(tmp_path) == ["cat.jpg", "cat.mov"]


# 5. Crash between hard link and unlink: undo cleans up the extra name.
def test_crash_between_link_and_unlink_is_undone(photos, monkeypatch):
    a = photos / "IMG_0001.JPG"
    data = a.read_bytes()

    def crash(path, *args, **kwargs):
        raise KeyboardInterrupt

    steps = plan({a: "new"})
    monkeypatch.setattr(rename.os, "unlink", crash)
    with pytest.raises(KeyboardInterrupt):
        apply(steps, photos)
    monkeypatch.undo()
    assert (photos / "new.jpg").exists() and a.exists()  # two names for one file
    manifest = next(photos.glob(".media-namer-undo-*.jsonl"))
    undo(manifest)
    assert _visible(photos) == ["IMG_0001.JPG", "IMG_0002.JPG"] and a.read_bytes() == data


def test_crash_after_rename_but_before_confirmation_is_undone(photos, monkeypatch):
    real = rename._confirm

    def crash(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(rename, "_confirm", crash)
    with pytest.raises(KeyboardInterrupt):
        apply(plan({photos / "IMG_0001.JPG": "new"}), photos)
    monkeypatch.setattr(rename, "_confirm", real)
    undo(next(photos.glob(".media-namer-undo-*.jsonl")))
    assert _visible(photos) == ["IMG_0001.JPG", "IMG_0002.JPG"]


# 6. Undo only renames back the file it renamed.
def test_undo_refuses_a_file_that_changed(photos):
    manifest, _ = apply(plan({photos / "IMG_0001.JPG": "new"}), photos)
    (photos / "new.jpg").write_bytes(b"replaced by something else")
    done, skipped = undo(manifest)
    assert done == 0 and "changed" in skipped[0][1]
    assert _visible(photos) == ["IMG_0002.JPG", "new.jpg"]


# 7. The cache keeps other runs' answers and follows the prompt version.
def test_cache_keeps_entries_from_earlier_runs(photos, monkeypatch):
    client = FakeClient(["one", "two"])
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=client, **kw))
    main([str(photos), "--ai"])
    main([str(photos), "--ai", "--limit", "1"])  # a smaller run must not forget the other file's answer
    main([str(photos), "--ai"])
    assert len(client.requests) == 2


def test_cache_is_ignored_when_the_prompt_changes(photos, monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=client, **kw))
    main([str(photos), "--ai"])
    monkeypatch.setattr(namers, "PROMPT", namers.PROMPT + " Be brief.")
    main([str(photos), "--ai"])
    assert len(client.requests) == 4


# 9. Swaps, chains and double undo.
def test_swapping_two_names_is_safe_and_undoable(tmp_path):
    a, b = make_jpeg(tmp_path / "a.jpg", size=(10, 10)), make_jpeg(tmp_path / "b.jpg", size=(20, 20))
    before = {p.name: p.read_bytes() for p in (a, b)}
    manifest, skipped = apply(plan({a: "b", b: "a"}), tmp_path)
    assert skipped == [] and _visible(tmp_path) == ["a_2.jpg", "b_2.jpg"]
    undo(manifest)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.suffix == ".jpg"} == before


def test_a_chain_of_renames_is_undoable(tmp_path):
    a, b, c = (make_jpeg(tmp_path / f"{n}.jpg", size=(i + 5, 5)) for i, n in enumerate("abc"))
    before = {p.name: p.read_bytes() for p in (a, b, c)}
    manifest, _ = apply(plan({a: "b", b: "c", c: "d"}), tmp_path)
    undo(manifest)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.suffix == ".jpg"} == before


def test_double_undo_is_refused_cleanly(photos, capsys):
    manifest, _ = apply(plan({photos / "IMG_0001.JPG": "new"}), photos)
    undo(manifest)
    assert main(["undo", str(manifest)]) == 2
    assert main(["undo", str(manifest) + ".undone"]) == 2
    assert "already" in capsys.readouterr().err
    assert _visible(photos) == ["IMG_0001.JPG", "IMG_0002.JPG"]


# 11. Files the tool writes get normal permissions.
@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_cache_file_has_normal_permissions(photos, monkeypatch):
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: ClaudeNamer(client=FakeClient(), **kw))
    main([str(photos), "--ai"])
    umask = os.umask(0)
    os.umask(umask)
    assert stat.S_IMODE((photos / cli.CACHE_NAME).stat().st_mode) == 0o666 & ~umask
