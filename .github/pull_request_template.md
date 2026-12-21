## What and why

<!-- What does this change do, and why is it needed? Link the issue or work package (WP-xx) if there is one. -->

## How it was tested

- [ ] `uv run pytest` (default suite)
- [ ] `uv run pytest -m cesium` (renderer changes only; needs `CESIUM_ION_TOKEN`)
- [ ] `uv run ruff check . && uv run ruff format --check .`

## Checklist

- [ ] Public signatures unchanged, or `docs/plan/02-module-api.md` and `tests/contract_snapshot.json` updated
- [ ] `CHANGELOG.md` updated under **[Unreleased]** for user-visible changes
- [ ] No secrets, `.env` files, personal GPX tracks or photos
