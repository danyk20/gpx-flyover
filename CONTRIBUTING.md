# Contributing to gpxflyover

Thanks for helping. This guide covers the development setup, the checks every change must pass, and the
conventions the code base follows.

## Development setup

Requirements: macOS or Linux, [uv](https://docs.astral.sh/uv/) 0.14 or newer, internet access for map tiles.
ffmpeg on `PATH` is optional (a bundled binary from `imageio-ffmpeg` is used otherwise).

```bash
uv sync                                   # creates .venv with Python 3.13 and all dependencies
uv run playwright install chromium        # browser used by the 3D renderer
cp .env.example .env                      # then add your CESIUM_ION_TOKEN (never commit .env)
```

uv manages everything: never use `pip` or a hand-made virtual environment. Add dependencies with `uv add <pkg>`
(or `uv add --dev <pkg>`) and commit the updated `uv.lock`.

## Checks

```bash
uv run pytest                             # unit tests (no network, browser or token needed)
uv run pytest -m network                  # tests that call web services
uv run pytest -m cesium                   # renderer tests: browser, internet and CESIUM_ION_TOKEN
uv run ruff check . && uv run ruff format --check .
```

The default test run deselects the `network`, `cesium` and `slow` markers, so it is fast and works offline.

### Pre-commit hooks

```bash
uvx pre-commit install                    # once per clone
uvx pre-commit run --all-files            # optional: check everything now
```

The hooks run ruff through `uv run` (same version as `uv.lock`), check YAML, TOML and JSON, and refuse `.env` files,
private keys, large files and GPX tracks outside `tests/fixtures/`.

## How the code is organised

* `PLAN.md` explains the architecture and the decisions behind it; `docs/plan/` holds the detailed specifications.
* Shared contracts live in `src/gpxflyover/models.py`, `config.py`, `render/base.py` and `hud/base.py`.
  Public signatures are recorded in `tests/contract_snapshot.json`. If you change one on purpose, update
  `docs/plan/02-module-api.md`, regenerate the snapshot with `uv run python scripts/snapshot_contracts.py`, and
  explain why in the pull request.
* Units are metres, seconds, degrees and m/s everywhere; conversions for display happen only in `hud/units.py`.
* Library code logs through `logging.getLogger(__name__)` and never prints.

## Commits and branches

* `main` is always green. Work on a branch (`feat/<topic>`, `fix/<topic>`, `docs/<topic>`, `wave/<n>-<topic>`)
  and merge once the checks pass.
* Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(camera): add orbit shot`, `fix(hud): clamp pace for slow walking`, `docs: …`, `test: …`, `chore: …`.
* Add a line to `CHANGELOG.md` under **[Unreleased]** for every user-visible change.

## Data and privacy

Never commit `.env`, tokens, or personal GPX tracks and photos. Tests use the synthetic tracks in
`tests/fixtures/` (regenerate them with `uv run python tests/fixtures/make_fixtures.py`). Tests that need a real
track skip when it is not present.
