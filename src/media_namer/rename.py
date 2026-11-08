"""Planning renames, carrying them out without ever replacing a file, and undoing them."""

from __future__ import annotations

import errno
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .naming import safe_stem
from .scan import PHOTO_TYPES

UNDO_PREFIX = ".media-namer-undo-"
HEADER = {"tool": "media-namer", "manifest": 2}
MAX_MANIFEST_BYTES = 20_000_000
SIDECAR_TYPES = {".xmp", ".aae"}


class RenameError(Exception):
    """A problem with a manifest or a rename request; printed as one clean error line."""


@dataclass
class Step:
    src: Path
    dst: Path


def group_key(path: Path) -> tuple[Path, str]:
    """Files that belong together share a folder and a name before the extension (IMG_0001.HEIC + IMG_0001.MOV)."""
    return path.parent, path.stem.casefold()


def _sidecar_index(folder: Path) -> dict[str, list[Path]]:
    """Sidecar files (.xmp, .aae) in a folder, keyed by the casefolded name before their extension: "img_0001" for
    IMG_0001.xmp, "img_0001.jpg" for IMG_0001.JPG.xmp."""
    index: dict[str, list[Path]] = {}
    for entry in sorted(os.listdir(folder)):
        p = folder / entry
        if p.suffix.lower() in SIDECAR_TYPES and not entry.startswith(".") and not p.is_symlink() and p.is_file():
            index.setdefault(p.stem.casefold(), []).append(p)
    return index


def _sidecars(index: dict[str, list[Path]], media: list[Path]) -> list[tuple[Path, str]]:
    """The sidecars belonging to these media files, each with the part of its name that follows the stem, so it can
    follow the new name: (IMG_0001.xmp, '.xmp') or (IMG_0001.JPG.xmp, '.jpg.xmp')."""
    found = []
    for m in media:
        found += [(p, m.suffix.lower() + p.suffix.lower()) for p in index.get(m.name.casefold(), [])]
    found += [(p, p.suffix.lower()) for p in index.get(media[0].stem.casefold(), [])]
    return found


def plan(names: dict[Path, str]) -> list[Step]:
    """One step per file whose name would change. Files that belong together (a Live Photo's picture and video,
    and .xmp/.aae sidecars) get one shared new name. New names stay in the file's own folder and never match an
    existing name there (ignoring letter case) or another planned name. Names arrive already cleaned (slugify, or a
    date); a final check still refuses anything that would leave the folder."""
    groups: dict[tuple[Path, str], list[Path]] = {}
    for src in names:
        groups.setdefault(group_key(src), []).append(src)
    taken: dict[Path, set[str]] = {}
    sidecars: dict[Path, dict[str, list[Path]]] = {}
    steps = []
    for (folder, _), media in groups.items():
        if folder not in taken:
            taken[folder] = {n.casefold() for n in os.listdir(folder)}
            sidecars[folder] = _sidecar_index(folder)
        leader = next((m for m in media if m.suffix.lower() in PHOTO_TYPES), media[0])
        stem = safe_stem(names[leader])
        members = [(m, m.suffix.lower()) for m in media] + _sidecars(sidecars[folder], media)
        if all(f"{stem}{tail}".casefold() == m.name.casefold() for m, tail in members):
            continue  # already named
        new_stem, n = stem, 2
        while any(f"{new_stem}{tail}".casefold() in taken[folder] for _, tail in members):
            new_stem, n = f"{stem}_{n}", n + 1
        for m, tail in members:
            new = f"{new_stem}{tail}"
            dst = folder / new
            if dst.parent != folder or Path(new).name != new or new in (".", "..") or "\\" in new:
                raise RenameError(f"refusing a new name that leaves the folder: {new!r}")
            taken[folder].add(new.casefold())
            steps.append(Step(m, dst))
    return steps


def move_no_clobber(src: Path, dst: Path) -> None:
    """Rename src to dst, failing if anything already exists at dst. A plain rename silently replaces an existing
    file on macOS and Linux, so a hard link (which refuses to replace) is made first and the old name removed. On
    disks without hard links (e.g. exFAT), fall back to a checked rename."""
    if os.path.lexists(dst):
        raise FileExistsError(errno.EEXIST, "already exists", str(dst))
    try:
        os.link(src, dst, follow_symlinks=False)
    except FileExistsError:
        raise
    except (OSError, NotImplementedError):
        if os.path.lexists(dst):
            raise FileExistsError(errno.EEXIST, "already exists", str(dst)) from None
        os.rename(src, dst)
        return
    try:
        os.unlink(src)
    except OSError:
        os.unlink(dst)  # put things back as they were: only the original name remains
        raise


def _rel(path: Path, folder: Path) -> str:
    return path.relative_to(folder).as_posix()


def _identity(path: Path) -> list[int]:
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


def _write(log, record: dict) -> None:
    log.write(json.dumps(record) + "\n")
    log.flush()
    os.fsync(log.fileno())


def _confirm(log, step: Step, folder: Path) -> None:
    _write(log, {"op": "done", "to": _rel(step.dst, folder)})


def apply(steps: list[Step], folder: Path, on_step=None) -> tuple[Path, list[tuple[Step, str]]]:
    """Carry out the steps. Before each rename an "intent" line (with the file's size and time, to recognise it
    later) is saved to disk, and a "done" line after it, so even a run killed mid-rename can be undone. Returns the
    manifest path and the steps that were skipped, with the reason."""
    manifest = folder / f"{UNDO_PREFIX}{datetime.now():%Y%m%d-%H%M%S-%f}.jsonl"
    skipped = []
    with open(manifest, "x", encoding="utf-8", newline="\n") as log:
        _write(log, HEADER)
        for step in steps:
            try:
                ident = _identity(step.src)
            except OSError as e:
                skipped.append((step, f"couldn't read it ({e.strerror or type(e).__name__})"))
                continue
            _write(log, {"op": "intent", "from": _rel(step.src, folder), "to": _rel(step.dst, folder), "id": ident})
            try:
                move_no_clobber(step.src, step.dst)
            except FileExistsError:
                _write(log, {"op": "failed", "to": _rel(step.dst, folder)})
                skipped.append((step, f"{step.dst.name} appeared since the preview; left unchanged"))
                continue
            except OSError as e:
                _write(log, {"op": "failed", "to": _rel(step.dst, folder)})
                skipped.append((step, f"couldn't rename ({e.strerror or type(e).__name__})"))
                continue
            _confirm(log, step, folder)
            if on_step:
                on_step(step)
    return manifest, skipped


@dataclass
class Record:
    old: Path  # the original name
    new: Path  # the name media-namer gave it
    ident: list[int]


def read_manifest(manifest: Path) -> tuple[Path, list[Record]]:
    """Every rename the manifest says was started (newest first). Every path must stay inside the manifest's
    folder."""
    if manifest.name.endswith(".undone") or (
            not manifest.exists() and manifest.with_name(manifest.name + ".undone").exists()):
        raise RenameError(f"{manifest.name} was already undone")
    folder = manifest.resolve().parent
    try:
        if manifest.stat().st_size > MAX_MANIFEST_BYTES:
            raise RenameError(f"{manifest.name} is too large to be an undo manifest")
        lines = manifest.read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise RenameError(f"couldn't read {manifest.name}: {e.strerror or type(e).__name__}") from None
    except UnicodeDecodeError:
        raise RenameError(f"{manifest.name} is not an undo manifest") from None
    try:
        records = [json.loads(line) for line in lines if line.strip()]
    except (ValueError, RecursionError):
        raise RenameError(f"{manifest.name} is not a valid undo manifest") from None
    if not records or records[0] != HEADER:
        raise RenameError(f"{manifest.name} is not a media-namer undo manifest")
    started: list[Record] = []
    for r in records[1:]:
        if not isinstance(r, dict) or r.get("op") not in ("intent", "done", "failed"):
            raise RenameError(f"{manifest.name} has a malformed line")
        if r["op"] == "done":
            continue  # the intent line describes the rename; undo checks the disk to see how far it got
        if r["op"] == "failed":
            if started and started[-1].new == folder / str(r.get("to")):
                started.pop()  # that rename never happened; whatever has that name now isn't ours
            continue
        ident = r.get("id")
        if not (isinstance(r.get("from"), str) and isinstance(r.get("to"), str) and isinstance(ident, list)
                and len(ident) == 2 and all(isinstance(x, int) for x in ident)):
            raise RenameError(f"{manifest.name} has a malformed line")
        old, new = folder / r["from"], folder / r["to"]
        for p, raw in ((old, r["from"]), (new, r["to"])):
            if Path(raw).is_absolute() or ".." in Path(raw).parts or not p.resolve().is_relative_to(folder):
                raise RenameError(f"{manifest.name} points outside its folder; refusing to use it")
        started.append(Record(old, new, ident))
    return folder, list(reversed(started))


def _same(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def undo(manifest: Path) -> tuple[int, list[tuple[Step, str]]]:
    """Rename files back. Never replaces a file, and only renames back a file whose size and time still match what
    was recorded, so a different file that has since taken the name is left alone."""
    _, records = read_manifest(manifest)
    done, skipped = 0, []
    for r in records:
        step = Step(r.new, r.old)
        if os.path.lexists(r.new) and os.path.lexists(r.old) and _same(r.new, r.old):
            os.unlink(r.new)  # interrupted between hard link and unlink: remove the extra name
            done += 1
            continue
        if not os.path.lexists(r.new):
            if os.path.lexists(r.old):
                continue  # the rename never happened (interrupted before it)
            skipped.append((step, f"{r.new.name} is no longer there"))
            continue
        try:
            if _identity(r.new) != r.ident:
                skipped.append((step, f"{r.new.name} has changed since it was renamed; left as it is"))
                continue
            move_no_clobber(r.new, r.old)
            done += 1
        except FileExistsError:
            skipped.append((step, f"{r.old.name} exists again; {r.new.name} left as it is"))
        except OSError as e:
            skipped.append((step, f"couldn't rename ({e.strerror or type(e).__name__})"))
    if not skipped:
        manifest.rename(manifest.with_name(manifest.name + ".undone"))
    return done, skipped
