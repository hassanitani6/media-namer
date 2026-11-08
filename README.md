# media-namer

Rename a folder of photos and videos from `IMG_0001.JPG` to something useful: the date each was taken, or (with
`--ai`) a few words describing what is in it, such as `golden-retriever-on-beach.jpg`.

It is built to be safe on a folder you care about:

- **Preview first.** Nothing changes until you add `--apply`.
- **One-command undo.** Every `--apply` writes an undo manifest; `media-namer undo` puts the old names back.
- **Never replaces a file.** If a new name is taken, it gets `_2`, `_3`... Names that differ only in letter case
  count as taken, because macOS and Windows treat them as the same file.
- **Stays in the folder.** Files are renamed in place; symbolic links and hidden files are skipped, so nothing outside
  the folder you chose is touched.
- **Keeps related files together.** `.xmp` and `.aae` sidecars (`IMG_0001.xmp` or `IMG_0001.JPG.xmp`) are renamed
  with their photo, and a Live Photo's picture and video (`IMG_0001.HEIC` + `IMG_0001.MOV`) get one shared name.

![Preview of new names for four sample photos](docs/demo.png)

## Install

Needs Python 3.11 or newer.

```bash
uv tool install "media-namer[ai] @ git+https://github.com/hassanitani6/media-namer"
# or: pipx install "media-namer[ai] @ git+https://github.com/hassanitani6/media-namer"
```

`[ai]` adds the Claude client for `--ai` and is optional. Naming videos with `--ai` also needs
[ffmpeg](https://ffmpeg.org/download.html) on your PATH.

iPhone HEIC photos: without extra help they are named by file date and can't be sent with `--ai`. If you install
[pillow-heif](https://pypi.org/project/pillow-heif/) into the same environment (for example
`uv tool install "media-namer[ai] @ git+..." --with pillow-heif`), media-namer uses it automatically. It is not
installed for you because its binary wheels are licensed GPLv2 (they bundle the x265 encoder), unlike this MIT tool.

## Try it

```bash
media-namer demo -o samples      # four synthetic sample photos
media-namer samples              # preview
media-namer samples --apply      # rename; prints the undo command
media-namer undo samples/.media-namer-undo-*.jsonl
```

## Usage

```bash
media-namer FOLDER                       # preview names from the date taken
media-namer FOLDER --apply               # rename for real
media-namer FOLDER --ai                  # preview names describing each picture
media-namer FOLDER --ai --apply          # rename with the previewed AI names
media-namer FOLDER --ai --limit 5        # try the AI on the first five files only
media-namer FOLDER --ai --hint "birds at a garden feeder"
media-namer undo FOLDER/.media-namer-undo-<time>.jsonl
media-namer doctor                       # environment report for bug reports
```

Add `--recursive` to include sub-folders; each file keeps its own folder. To work on a folder literally called
`undo`, `demo` or `doctor`, write `./undo`.

### Date names (the default)

A photo is named after the date and time in its EXIF data (`2024-06-01_10-15-00.jpg`). Videos, screenshots and
photos without that data use the file's last-modified time. No network access is used.

### AI names (`--ai`)

Set your Anthropic API key in the environment first. The key is read only from `ANTHROPIC_API_KEY`; it is never
written to disk or printed.

```bash
export ANTHROPIC_API_KEY=...      # PowerShell: $env:ANTHROPIC_API_KEY = "..."
```

The default model is `claude-haiku-5-5`; choose another with `--model`. Each file is one small API request (a Live
Photo counts once), so `--limit` is a cheap way to check the results first. The answers are kept in
`FOLDER/.media-namer-ai-cache.json`, so `--apply` uses exactly the names you saw instead of asking again. A file that
changed since, or a different model, hint or prompt, means asking again. Names read back from the cache are cleaned
again, so an edited cache can't produce a name outside the folder.

The run stops, before anything is renamed, if the service rejects the key (HTTP 401/403), the rate limit or quota is
still exceeded after retrying (HTTP 429), or three requests in a row fail.

#### What `--ai` sends

For each file, and nothing else:

- one JPEG, at most 1024 pixels on the long side, rebuilt from the picture's pixels alone, so no metadata goes with
  it: no EXIF (camera, date, **GPS location**), XMP, colour profile, JPEG comment or PNG text. For a video, a single
  representative frame chosen by ffmpeg is sent instead, rebuilt the same way;
- the fixed prompt in [`namers.py`](src/media_namer/namers.py);
- your `--hint` text, if you gave one.

File names, folder names and metadata are never sent. What Anthropic does with requests is covered by its own terms;
don't use `--ai` on pictures you aren't comfortable sending to a third party.

## Undo

`--apply` writes `FOLDER/.media-namer-undo-<time>.jsonl`. Before each rename it saves what it is about to do (with
the file's size and time), and after it, that it's done, so even a run killed mid-rename can be undone.
`media-namer undo` renames files back, newest first. It only renames back a file whose size and time still match:
a file edited since, or a different file that took the name, is left alone and reported, and the manifest is kept so
you can sort it out and run undo again. After a complete undo the manifest is renamed to `.jsonl.undone`, and
undoing it again is refused.

## Limits

- Names come from the first matching data: EXIF date, then file date. A copied or edited file may carry a newer file
  date than when it was taken.
- AI descriptions can be wrong or vague. Preview before applying.
- Descriptions are cut to 80 characters, at a word boundary.
- Images larger than Pillow's decompression-bomb limit are skipped with `--ai` and named by file date offline.
- On disks without hard links (some USB drives formatted as exFAT), the "never replace" check and the rename are two
  steps instead of one; avoid running other programs that create files in the same folder at the same moment.

## Licence

MIT, see [LICENSE](LICENSE). Dependencies keep their own licences: Pillow (MIT-CMU) and the optional `anthropic`
client (Apache-2.0). pillow-heif, if you choose to add it, is BSD-3-Clause as source and GPLv2 as binary wheels.
