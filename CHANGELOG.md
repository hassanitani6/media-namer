# Changelog

## 0.1.0 - unreleased

First public version.

- Preview by default; `--apply` renames and writes an undo manifest; `media-namer undo` restores the original names.
- Offline names from the date a photo was taken (EXIF), or the file date; `--ai` names from a short description by
  Claude, sending only a small metadata-free image.
- Never replaces an existing file, ignores letter case when checking for clashes, skips symbolic links and hidden
  files, and avoids names Windows reserves.
- AI answers from a preview are reused by `--apply`, so you get the names you previewed without paying twice.
- Sidecars (`.xmp`, `.aae`) move with their photo; a Live Photo's picture and video share one name.
- The image sent with `--ai` is rebuilt from pixels only, so no metadata is sent.
- Stops before renaming anything on a refused key, an exhausted quota, or three AI failures in a row.
- Undo is crash-safe and only renames back files that are unchanged since the rename.
- Descriptions are capped at 80 characters.
