import json

import pytest

from conftest import make_jpeg
from media_namer import rename
from media_namer.rename import RenameError, apply, move_no_clobber, plan, read_manifest, undo


def _bytes(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir() if not p.name.startswith(".")}


def test_plan_avoids_existing_names_ignoring_case(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    make_jpeg(tmp_path / "Cat.JPG")
    steps = plan({a: "cat"})
    assert [s.dst.name for s in steps] == ["cat_2.jpg"]


def test_plan_gives_two_files_with_the_same_description_different_names(tmp_path):
    a, b = make_jpeg(tmp_path / "a.jpg"), make_jpeg(tmp_path / "b.jpg")
    assert [s.dst.name for s in plan({a: "dog", b: "dog"})] == ["dog.jpg", "dog_2.jpg"]


def test_plan_skips_files_that_already_have_the_name(tmp_path):
    a = make_jpeg(tmp_path / "Dog.JPG")
    assert plan({a: "dog"}) == []


def test_plan_keeps_files_in_their_own_folder(tmp_path):
    (tmp_path / "sub").mkdir()
    a = make_jpeg(tmp_path / "sub" / "a.jpg")
    assert plan({a: "x"})[0].dst.parent == a.parent


def test_move_never_replaces_an_existing_file(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    b = make_jpeg(tmp_path / "b.jpg", size=(10, 10))
    before = _bytes(tmp_path)
    with pytest.raises(FileExistsError):
        move_no_clobber(a, b)
    assert _bytes(tmp_path) == before


def test_move_falls_back_when_hard_links_are_unsupported(tmp_path, monkeypatch):
    a = make_jpeg(tmp_path / "a.jpg")
    data = a.read_bytes()

    def no_links(*args, **kwargs):
        raise OSError(1, "Operation not permitted")

    monkeypatch.setattr(rename.os, "link", no_links)
    move_no_clobber(a, tmp_path / "b.jpg")
    assert not a.exists() and (tmp_path / "b.jpg").read_bytes() == data


def test_a_file_that_appears_after_the_preview_is_never_replaced(photos):
    a = photos / "IMG_0001.JPG"
    steps = plan({a: "new-name"})
    intruder = photos / "new-name.jpg"
    intruder.write_bytes(b"someone else's file")
    manifest, skipped = apply(steps, photos)
    assert intruder.read_bytes() == b"someone else's file"
    assert a.exists() and len(skipped) == 1
    assert read_manifest(manifest)[1] == []


def test_apply_then_undo_restores_every_name_and_byte(photos):
    before = _bytes(photos)
    steps = plan({p: f"pic-{i}" for i, p in enumerate(sorted(photos.iterdir()))})
    manifest, skipped = apply(steps, photos)
    assert skipped == [] and set(_bytes(photos)) == {"pic-0.jpg", "pic-1.jpg"}
    done, skipped = undo(manifest)
    assert done == 2 and skipped == []
    assert _bytes(photos) == before
    assert manifest.with_name(manifest.name + ".undone").exists()


def test_undo_never_replaces_a_file_that_took_the_original_name(photos):
    steps = plan({photos / "IMG_0001.JPG": "x"})
    manifest, _ = apply(steps, photos)
    (photos / "IMG_0001.JPG").write_bytes(b"new file with the old name")
    done, skipped = undo(manifest)
    assert done == 0 and len(skipped) == 1
    assert (photos / "IMG_0001.JPG").read_bytes() == b"new file with the old name"
    assert (photos / "x.jpg").exists() and manifest.exists()


def test_an_interrupted_run_can_be_undone(photos, monkeypatch):
    real = rename.move_no_clobber
    calls = []

    def crash_on_second(src, dst):
        calls.append(src)
        if len(calls) == 2:
            raise KeyboardInterrupt
        real(src, dst)

    monkeypatch.setattr(rename, "move_no_clobber", crash_on_second)
    before = _bytes(photos)
    steps = plan({p: f"n{i}" for i, p in enumerate(sorted(photos.iterdir()))})
    with pytest.raises(KeyboardInterrupt):
        apply(steps, photos)
    monkeypatch.setattr(rename, "move_no_clobber", real)
    manifest = next(photos.glob(".media-namer-undo-*.jsonl"))
    assert undo(manifest) == (1, [])
    assert _bytes(photos) == before


@pytest.mark.parametrize("line", [
    {"op": "intent", "from": "../escape.jpg", "to": "a.jpg", "id": [1, 1]},
    {"op": "intent", "from": "/etc/passwd", "to": "a.jpg", "id": [1, 1]},
    {"op": "intent", "from": "a.jpg", "to": "sub/../../b.jpg", "id": [1, 1]},
])
def test_manifests_pointing_outside_their_folder_are_refused(tmp_path, line):
    m = tmp_path / ".media-namer-undo-x.jsonl"
    m.write_text(json.dumps(rename.HEADER) + "\n" + json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(RenameError, match="outside"):
        read_manifest(m)


@pytest.mark.parametrize("text", ["", "not json\n", '{"tool": "other"}\n', "[" * 100000 + "\n"])
def test_bad_manifests_give_a_clean_error(tmp_path, text):
    m = tmp_path / "m.jsonl"
    m.write_text(text, encoding="utf-8")
    with pytest.raises(RenameError):
        read_manifest(m)


def test_plan_never_produces_a_windows_device_name(tmp_path):
    a = make_jpeg(tmp_path / "a.jpg")
    assert plan({a: "con"})[0].dst.name == "con-file.jpg"
    assert plan({a: ""})[0].dst.name == "unnamed.jpg"
