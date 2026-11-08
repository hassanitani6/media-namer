"""media-namer: give photos and videos descriptive names, safely.

    media-namer FOLDER                 preview new names (date taken; nothing is changed)
    media-namer FOLDER --ai            preview names describing each picture (asks Claude; see README)
    media-namer FOLDER --apply         rename for real and write an undo manifest
    media-namer undo MANIFEST          put the original names back
    media-namer demo [-o DIR]          a folder of synthetic sample photos to try it on
    media-namer doctor [--json]        environment report for bug reports
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from . import __version__

CACHE_NAME = ".media-namer-ai-cache.json"
MAX_CACHE_BYTES = 20_000_000


class CliError(Exception):
    """A problem with the user's input; printed as one clean error line."""


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="media-namer", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"media-namer {__version__}")
    p.add_argument("folder", type=Path, help="folder of photos and videos")
    p.add_argument("--apply", action="store_true", help="rename for real (default: preview only)")
    p.add_argument("--ai", action="store_true", help="describe each picture with Claude instead of using dates")
    from .namers import DEFAULT_MODEL
    p.add_argument("--model", default=None, help=f"Claude model for --ai (default: {DEFAULT_MODEL})")
    p.add_argument("--hint", help="extra context for --ai, e.g. 'birds at a feeder' (sent to the AI)")
    p.add_argument("--recursive", action="store_true", help="include sub-folders")
    p.add_argument("--limit", type=int, help="only the first N files (useful to try --ai cheaply)")
    p.add_argument("-q", "--quiet", action="store_true")
    return p


def _rel(path: Path, folder: Path) -> str:
    return path.relative_to(folder).as_posix()


def prompt_version() -> str:
    """Changes whenever the prompt text changes, so answers to an older prompt aren't reused."""
    from . import namers

    return hashlib.sha256(namers.PROMPT.encode("utf-8")).hexdigest()[:12]


def _cache_header(model: str, hint: str | None) -> dict:
    return {"model": model, "hint": hint, "prompt": prompt_version()}


def _load_cache(folder: Path, model: str, hint: str | None) -> dict:
    """Earlier AI answers for this folder, with every name cleaned again: the cache is a plain file anyone could
    edit, so nothing in it is trusted to be a safe file name."""
    from .naming import slugify

    path = folder / CACHE_NAME
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_CACHE_BYTES:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}  # a missing or damaged cache only means asking the AI again
    if not isinstance(data, dict) or any(data.get(k) != v for k, v in _cache_header(model, hint).items()):
        return {}
    files = data.get("files")
    if not isinstance(files, dict):
        return {}
    clean = {}
    for rel, entry in files.items():
        if isinstance(rel, str) and isinstance(entry, dict) and isinstance(entry.get("slug"), str):
            clean[rel] = {"fp": entry.get("fp"), "slug": slugify(entry["slug"])}
    return clean


def _normal_permissions(path: str) -> None:
    """mkstemp creates files readable only by you; give the cache the permissions any new file would get."""
    umask = os.umask(0)
    os.umask(umask)
    os.chmod(path, 0o666 & ~umask)


def _save_cache(folder: Path, model: str, hint: str | None, files: dict) -> None:
    dest = folder / CACHE_NAME
    if dest.is_symlink():
        return
    fd, name = tempfile.mkstemp(dir=folder, prefix=f"{CACHE_NAME}.", suffix=".part")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({**_cache_header(model, hint), "files": files}, f, indent=1)
        _normal_permissions(name)
        os.replace(name, dest)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def _fingerprint(path: Path) -> list[int]:
    st = path.stat()
    return [st.st_size, st.st_mtime_ns]


MAX_FAILURES_IN_A_ROW = 3


def name_files(files: list[Path], folder: Path, args, say) -> tuple[dict[Path, str], list[str]]:
    from .namers import DEFAULT_MODEL, ClaudeNamer, NamerError, SetupError, offline_name
    from .rename import group_key
    from .scan import PHOTO_TYPES

    names, problems = {}, []
    if not args.ai:
        for f in files:
            try:
                names[f] = offline_name(f)
            except OSError as e:
                problems.append(f"{f.name}: skipped ({e.strerror or type(e).__name__})")
        return names, problems
    model = args.model or DEFAULT_MODEL
    namer = ClaudeNamer(model=model, hint=args.hint)
    cache = _load_cache(folder, model, args.hint)
    has_photo = {group_key(f) for f in files if f.suffix.lower() in PHOTO_TYPES}
    failures = 0
    try:
        for i, f in enumerate(files, 1):
            if f.suffix.lower() not in PHOTO_TYPES and group_key(f) in has_photo:
                names[f] = ""  # a Live Photo's video takes its picture's name; no need to ask about it
                continue
            rel, fp = _rel(f, folder), _fingerprint(f)
            hit = cache.get(rel)
            if isinstance(hit, dict) and hit.get("fp") == fp:
                names[f] = hit["slug"]
                continue
            try:
                names[f] = namer(f)
                failures = 0
            except NamerError as e:
                problems.append(f"{f.name}: skipped ({e})")
                failures += 1
                if failures >= MAX_FAILURES_IN_A_ROW:
                    raise SetupError(f"stopped after {failures} failed AI requests in a row (last: {e}); "
                                     "nothing was renamed") from None
                continue
            cache[rel] = {"fp": fp, "slug": names[f]}
            say(f"  asked the AI about {i}/{len(files)}: {f.name}")
    finally:
        if cache:
            _save_cache(folder, model, args.hint, cache)
    return names, problems


def _run(args) -> int:
    from .rename import apply, plan
    from .scan import MEDIA_TYPES, find_media

    def say(msg: str) -> None:
        if not args.quiet:
            print(msg)

    folder = args.folder.expanduser()
    if not folder.is_dir():
        raise CliError(f"{folder} is not a folder")
    if folder.is_symlink():
        raise CliError(f"{folder} is a symbolic link; give the real folder instead")
    folder = folder.resolve()
    if args.limit is not None and args.limit < 1:
        raise CliError("--limit must be 1 or more")
    if not args.ai and (args.model or args.hint):
        raise CliError("--model and --hint only apply with --ai")
    files = find_media(folder, args.recursive)
    if args.limit:
        files = files[: args.limit]
    if not files:
        raise CliError(f"no photos or videos found (looked for {', '.join(sorted(MEDIA_TYPES))})")
    names, problems = name_files(files, folder, args, say)
    steps = plan(names)
    for p in problems:
        print(p, file=sys.stderr)
    if not steps:
        say("Nothing to rename: every file already has its new name.")
        return 1 if problems else 0
    if not args.apply:
        for s in steps:
            say(f"{_rel(s.src, folder)}  ->  {s.dst.name}")
        say(f"\nPreview only: {len(steps)} file(s) would be renamed. Run again with --apply to rename them.")
        return 1 if problems else 0
    manifest, skipped = apply(steps, folder, on_step=lambda s: say(f"{_rel(s.src, folder)}  ->  {s.dst.name}"))
    for s, why in skipped:
        print(f"{s.src.name}: {why}", file=sys.stderr)
    say(f"\nRenamed {len(steps) - len(skipped)} of {len(steps)} file(s).")
    say(f"To undo: media-namer undo {manifest}")
    return 1 if (problems or skipped) else 0


def _undo(argv: list[str]) -> int:
    from .rename import undo

    if len(argv) != 1:
        raise CliError("usage: media-namer undo MANIFEST (the .jsonl file named after --apply)")
    done, skipped = undo(Path(argv[0]).expanduser())
    for s, why in skipped:
        print(f"{s.src.name}: {why}", file=sys.stderr)
    print(f"Restored {done} original name(s)." + (f" {len(skipped)} left as they are." if skipped else ""))
    return 1 if skipped else 0


def _demo(argv: list[str]) -> int:
    from .demo import make

    p = argparse.ArgumentParser(prog="media-namer demo")
    p.add_argument("-o", "--out-dir", type=Path, default=Path("media-namer-demo"))
    out = p.parse_args(argv).out_dir
    if out.exists() and not out.is_dir():
        raise CliError(f"{out} is not a folder (a file has that name); choose another -o")
    try:
        made = make(out)
    except FileExistsError as e:
        raise CliError(str(e)) from None
    print(f"Made {len(made)} sample photos in {out}. Try:  media-namer {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    argv = list(sys.argv[1:] if argv is None else argv)
    from .namers import NamerError, SetupError
    from .rename import RenameError
    try:
        if argv[:1] == ["doctor"]:
            extra = [a for a in argv[1:] if a != "--json"]
            if extra:
                raise CliError(f"unexpected argument(s) for doctor: {' '.join(extra)}")
            from .doctor import run
            return run(as_json="--json" in argv[1:])
        if argv[:1] == ["undo"]:
            return _undo(argv[1:])
        if argv[:1] == ["demo"]:
            return _demo(argv[1:])
        return _run(_parser().parse_args(argv))
    except (CliError, SetupError, RenameError, NamerError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"error: {e.strerror or type(e).__name__}: {e.filename or ''}".rstrip(": "), file=sys.stderr)
        return 2
