# Contributing

Thanks for helping! Small, focused pull requests are easiest to review.

## Set up

```bash
uv sync --all-extras
uv run pytest
uv run ruff check .
```

## Ground rules

- Bug fixes come with a test that fails before the fix and passes after it.
- Test images are generated in the tests (`tests/conftest.py`); never commit real photos or videos.
- Tests never call a real AI service; use the `FakeClient` in `tests/conftest.py`.
- Any change to what is sent to the AI provider must update the README section "What --ai sends" in the same pull
  request.
- No telemetry, and no new required dependencies without an issue first.

## Where things are

`scan.py` finds files without leaving the folder; `naming.py` makes safe, unique names; `namers.py` gets names from
dates or from Claude; `rename.py` plans, renames without replacing anything, and undoes; `cli.py` ties it together;
`demo.py` makes synthetic sample photos; `doctor.py` the environment report.
