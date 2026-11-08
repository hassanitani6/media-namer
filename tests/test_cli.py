import json

import pytest

from conftest import FakeClient, make_jpeg
from media_namer import cli, doctor, namers
from media_namer.cli import main


def _listing(folder):
    return sorted((p.name, p.read_bytes()) for p in folder.iterdir())


def test_preview_changes_nothing(photos, capsys):
    before = _listing(photos)
    assert main([str(photos)]) == 0
    out = capsys.readouterr().out
    assert "IMG_0001.JPG  ->  2024-06-01_10-15-00.jpg" in out and "Preview only" in out
    assert _listing(photos) == before


def test_apply_and_undo_from_the_command_line(photos, capsys):
    before = _listing(photos)
    assert main([str(photos), "--apply"]) == 0
    names = {p.name for p in photos.iterdir() if not p.name.startswith(".")}
    assert names == {"2024-06-01_10-15-00.jpg", "2024-06-01_10-16-30.jpg"}
    manifest = next(photos.glob(".media-namer-undo-*.jsonl"))
    assert str(manifest) in capsys.readouterr().out
    assert main(["undo", str(manifest)]) == 0
    assert [x for x in _listing(photos) if not x[0].startswith(".")] == before


def test_second_apply_has_nothing_to_do(photos, capsys):
    main([str(photos), "--apply"])
    assert main([str(photos), "--apply"]) == 0
    assert "Nothing to rename" in capsys.readouterr().out


@pytest.mark.parametrize("args, message", [
    (["--model", "x"], "only apply with --ai"),
    (["--hint", "x"], "only apply with --ai"),
    (["--limit", "0"], "--limit"),
])
def test_bad_options_are_clean_errors(photos, capsys, args, message):
    assert main([str(photos), *args]) == 2
    assert message in capsys.readouterr().err


def test_not_a_folder(tmp_path, capsys):
    f = tmp_path / "file.jpg"
    make_jpeg(f)
    assert main([str(f)]) == 2
    assert "not a folder" in capsys.readouterr().err


def test_empty_folder(tmp_path, capsys):
    assert main([str(tmp_path)]) == 2
    assert "no photos or videos" in capsys.readouterr().err


def test_missing_key_stops_before_anything_changes(photos, capsys, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    before = _listing(photos)
    assert main([str(photos), "--ai", "--apply"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err
    assert _listing(photos) == before


def test_ai_preview_answers_are_reused_by_apply(photos, monkeypatch, capsys):
    client = FakeClient(["red apple", "blue sky"])
    monkeypatch.setattr(cli, "_parser", cli._parser)  # keep the real parser
    real = namers.ClaudeNamer
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: real(client=client, **kw))
    assert main([str(photos), "--ai"]) == 0
    assert len(client.requests) == 2
    assert main([str(photos), "--ai", "--apply"]) == 0
    assert len(client.requests) == 2  # no second round of AI calls
    names = {p.name for p in photos.iterdir() if not p.name.startswith(".")}
    assert names == {"red-apple.jpg", "blue-sky.jpg"}
    cache = json.loads((photos / cli.CACHE_NAME).read_text(encoding="utf-8"))
    assert "sk-" not in json.dumps(cache)


def test_changed_file_is_asked_about_again(photos, monkeypatch):
    client = FakeClient(["one", "two", "three"])
    real = namers.ClaudeNamer
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: real(client=client, **kw))
    main([str(photos), "--ai", "--limit", "1"])
    make_jpeg(photos / "IMG_0001.JPG", size=(10, 10))  # the photo was edited since the preview
    main([str(photos), "--ai", "--limit", "1"])
    assert len(client.requests) == 2


def test_damaged_cache_is_ignored(photos, monkeypatch):
    (photos / cli.CACHE_NAME).write_text("[" * 50000, encoding="utf-8")
    client = FakeClient()
    real = namers.ClaudeNamer
    monkeypatch.setattr(namers, "ClaudeNamer", lambda **kw: real(client=client, **kw))
    assert main([str(photos), "--ai"]) == 0


def test_undo_usage_and_bad_manifest(tmp_path, capsys):
    assert main(["undo"]) == 2
    bad = tmp_path / "x.jsonl"
    bad.write_text("nope", encoding="utf-8")
    assert main(["undo", str(bad)]) == 2
    assert "not a valid undo manifest" in capsys.readouterr().err


def test_demo_makes_samples_and_refuses_to_overwrite(tmp_path, capsys):
    out = tmp_path / "demo"
    assert main(["demo", "-o", str(out)]) == 0
    assert len(list(out.iterdir())) == 4
    assert main(["demo", "-o", str(out)]) == 2
    assert "already exists" in capsys.readouterr().err


def test_doctor_reports_key_presence_but_never_the_key(monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-DO-NOT-PRINT")
    assert main(["doctor", "--json"]) in (0, 1)
    out = capsys.readouterr().out
    assert "sk-test" not in out and json.loads(out)["ANTHROPIC_API_KEY"] == "set"


def test_doctor_hides_home_and_email():
    text = doctor.redact("/Users/someone/x and C:\\Users\\someone\\y owner@example.com api_key=abc123")
    assert "someone" not in text and "owner@example.com" not in text and "abc123" not in text
