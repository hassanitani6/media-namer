import base64
from datetime import datetime
from io import BytesIO

import pytest
from PIL import Image

from conftest import FakeClient, make_jpeg, set_mtime
from media_namer import namers
from media_namer.namers import ClaudeNamer, NamerError, SetupError, offline_name


def test_offline_uses_the_date_the_photo_was_taken(tmp_path):
    p = make_jpeg(tmp_path / "a.jpg", "2023:12:24 18:30:05")
    set_mtime(p, datetime(2020, 1, 1))
    assert offline_name(p) == "2023-12-24_18-30-05"


def test_offline_falls_back_to_the_file_date(tmp_path):
    p = make_jpeg(tmp_path / "a.jpg")
    set_mtime(p, datetime(2021, 5, 6, 7, 8, 9))
    assert offline_name(p) == "2021-05-06_07-08-09"
    bad = make_jpeg(tmp_path / "b.jpg", "not a date")
    set_mtime(bad, datetime(2021, 5, 6, 7, 8, 9))
    assert offline_name(bad) == "2021-05-06_07-08-09"


def test_offline_videos_use_the_file_date(tmp_path):
    v = tmp_path / "clip.mov"
    v.write_bytes(b"\0" * 10)
    set_mtime(v, datetime(2022, 2, 3, 4, 5, 6))
    assert offline_name(v) == "2022-02-03_04-05-06"


def _sent_image(req) -> bytes:
    return base64.standard_b64decode(req["messages"][0]["content"][0]["source"]["data"])


def test_ai_request_sends_only_a_small_image_without_metadata_and_the_prompt(tmp_path):
    p = make_jpeg(tmp_path / "secret-family-name.jpg", "2024:01:01 00:00:00", gps=True, size=(3000, 2000))
    client = FakeClient(["Golden Retriever On Beach"])
    assert ClaudeNamer(client=client)(p) == "golden-retriever-on-beach"
    req = client.requests[0]
    assert "secret-family-name" not in repr(req) and str(tmp_path) not in repr(req)
    with Image.open(BytesIO(_sent_image(req))) as im:
        assert max(im.size) <= 1024
        assert len(im.getexif()) == 0 and "exif" not in im.info
    assert req["messages"][0]["content"][1]["text"] == namers.PROMPT


def test_hint_is_sent_only_when_given(tmp_path):
    p = make_jpeg(tmp_path / "a.jpg")
    client = FakeClient()
    ClaudeNamer(client=client, hint="birds at a feeder")(p)
    assert "birds at a feeder" in client.requests[0]["messages"][0]["content"][1]["text"]


def test_api_errors_skip_the_file_without_leaking_details(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-DO-NOT-PRINT")
    p = make_jpeg(tmp_path / "a.jpg")
    client = FakeClient(error=RuntimeError("bad key sk-test-DO-NOT-PRINT"))
    with pytest.raises(NamerError) as e:
        ClaudeNamer(client=client)(p)
    assert "sk-test" not in str(e.value)


def test_missing_key_is_a_setup_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SetupError, match="ANTHROPIC_API_KEY"):
        ClaudeNamer()


def test_corrupt_image_is_skipped(tmp_path):
    p = tmp_path / "broken.jpg"
    p.write_bytes(b"not really a jpeg")
    with pytest.raises(NamerError):
        ClaudeNamer(client=FakeClient())(p)


def test_video_without_ffmpeg_is_a_setup_error(tmp_path, monkeypatch):
    monkeypatch.setattr(namers.shutil, "which", lambda name: None)
    v = tmp_path / "clip.mp4"
    v.write_bytes(b"\0")
    with pytest.raises(SetupError, match="ffmpeg"):
        ClaudeNamer(client=FakeClient())(v)


def test_video_frame_is_extracted_without_a_shell_and_without_metadata(tmp_path, monkeypatch):
    v = tmp_path / "clip; rm -rf ~.mp4"
    v.write_bytes(b"\0")
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"], seen["kwargs"] = cmd, kwargs
        make_jpeg(type(v)(cmd[-1]), size=(1920, 1080))

    monkeypatch.setattr(namers.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(namers.subprocess, "run", fake_run)
    client = FakeClient(["a-video"])
    assert ClaudeNamer(client=client)(v) == "a-video"
    assert isinstance(seen["cmd"], list) and "shell" not in seen["kwargs"]
    assert str(v) in seen["cmd"] and "-map_metadata" in seen["cmd"] and "timeout" in seen["kwargs"]
    with Image.open(BytesIO(_sent_image(client.requests[0]))) as im:
        assert max(im.size) <= 1024


@pytest.mark.skipif(namers.shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_real_ffmpeg_frame_from_a_synthetic_video(tmp_path):
    import subprocess
    v = tmp_path / "bars.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=10",
                    "-t", "1", "-pix_fmt", "yuv420p", str(v)], check=True, timeout=60)
    client = FakeClient(["test-pattern"])
    assert ClaudeNamer(client=client)(v) == "test-pattern"
    with Image.open(BytesIO(_sent_image(client.requests[0]))) as im:
        assert im.size == (1024, 576)
