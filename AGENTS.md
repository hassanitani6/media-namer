# Notes for coding agents

- Install: `uv sync --all-extras`. Test: `uv run pytest` (about a second). Lint: `uv run ruff check .`.
- Package code is in `src/media_namer/`. Every rename goes through `rename.move_no_clobber`, which must never
  replace an existing file.
- Every change needs a test; test images are synthetic and generated in `tests/conftest.py`.
- Never call a real AI API in tests, never log API keys or image data, and do not commit photos or videos.
