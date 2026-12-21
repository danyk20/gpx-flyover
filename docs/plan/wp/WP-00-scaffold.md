# WP-00 — uv scaffold, contracts, stubs, fixtures

**Wave 0 · runs in parallel with WP-01 · blocks everything else**

## Goal
Create the uv-managed package with every module stubbed, the frozen contracts in place, synthetic GPX fixtures,
shared test helpers and the contract-snapshot test. After WP-00, `uv run --frozen pytest -q` is green, and every
later WP only fills in function bodies.

## Files you own
Everything that does not exist yet, except `spikes/**` (WP-01) and `docs/**` (orchestrator). Notably:
`pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`, `.env.example`, `README.md`, all of `src/gpxflyover/**`
(stubs), `scripts/snapshot_contracts.py`, `tests/**`.
**Exception to protocol rule 3:** this WP may run `uv init`, `uv add`, `uv python pin` and `uv sync`.

## Steps

1. **Project** (repository root, which already contains `PLAN.md`, `docs/` and the demo GPX):
   ```bash
   uv init --package --name gpxflyover --python 3.13 --vcs none --author-from none --no-readme .
   uv python pin 3.13
   uv add gpxpy numpy scipy pillow pillow-heif pydantic pyyaml typer rich playwright imageio-ffmpeg python-dotenv timezonefinder
   uv add --dev pytest pytest-cov ruff
   uv run playwright install chromium     # reuses ~/Library/Caches/ms-playwright when the revision matches
   ```
   Then edit `pyproject.toml`:
   * `[project.scripts] gpxflyover = "gpxflyover.cli:main"` (replace the entry uv generated).
   * `[tool.pytest.ini_options]`: `testpaths = ["tests"]`, `addopts = "-m 'not network and not cesium and not slow'"`,
     markers `network: needs internet`, `cesium: needs a browser, internet and CESIUM_ION_TOKEN`, `slow: > 10 s`.
   * `[tool.ruff]`: `line-length = 120`, `target-version = "py312"`; `[tool.ruff.lint] select = ["E", "F", "I", "B", "UP", "SIM"]`.
   * `requires-python = ">=3.12"`.
   If `uv init` complains about the existing files, create `pyproject.toml` by hand with the same content (build
   backend `uv_build`, package in `src/gpxflyover`) and continue with `uv add`.

2. **Contracts, verbatim** from `docs/plan/01-contracts.md`: `src/gpxflyover/models.py`, `config.py`,
   `render/base.py`, `hud/base.py`. Presets `src/gpxflyover/presets/{landscape,vertical,square,draft}.yaml` plus an
   empty `presets/__init__.py`.

3. **Stubs** for every module in `docs/plan/02-module-api.md`: write imports, constants, dataclasses and class
   attributes in full; every function and method body is `raise NotImplementedError("WP-xx")` with the owning WP.
   Create the package `__init__.py` files: `io`, `processing`, `enrich`, `camera`, `render`, `render/cesium`, `hud`,
   `hud/widgets`, `video`. `src/gpxflyover/__init__.py` defines `__version__ = "0.1.0"`. Do **not** create
   `render/cesium/web/` (WP-06 owns it). `__main__.py` calls `gpxflyover.cli.main()`.
   `cli.py` stub: `app = typer.Typer(no_args_is_help=True, add_completion=False)`, one working command `version`
   (prints `__version__`), `main()` calls `app()`, `parse_set_options` raises `NotImplementedError("WP-19")`.

4. **Housekeeping files**
   * `.gitignore`: `.venv/ __pycache__/ .pytest_cache/ .ruff_cache/ .DS_Store dist/ .env .gpxflyover/ *.mp4 /*.gpx
     samples/ spikes/out/ tests/output/`. (Root-level GPX files are personal data; `tests/fixtures/*.gpx` stay
     tracked; `tests/output/` holds review images written by HUD tests.)
   * `.env.example`:
     ```
     # Cesium ion access token (https://ion.cesium.com/tokens) — needed for providers "cesium" and "google3d"
     CESIUM_ION_TOKEN=
     # Optional: Google Maps Platform key with Map Tiles API enabled (use Google directly instead of via ion)
     GOOGLE_MAPS_API_KEY=
     ```
   * `README.md`: three short paragraphs (what it is, `uv sync` + `uv run gpxflyover --help`, link to PLAN.md). WP-20
     writes the real one.

5. **Fixtures**: `tests/fixtures/make_fixtures.py` (stdlib only: string templates, `math`, `datetime`) writes the GPX
   files below into `tests/fixtures/`; run it once with `uv run --frozen python tests/fixtures/make_fixtures.py` and
   keep both the script and the outputs. Start time `2026-06-01T08:00:00Z` unless stated, GPX 1.1 namespace, `creator="fixtures"`.

   | File | Content | Facts the tests rely on |
   |---|---|---|
   | `straight_line.gpx` | 101 points due north from (46.0, 7.0), 1 s apart, latitude step = 10 m / 111 195 m per deg, ele 1000 | distance 1000 m ± 1, speed 10 m/s, gain 0 |
   | `climb_loop.gpx` | 361 points on a circle of radius 500 m around (46.5, 8.0), 2 s apart, ele = 1000 + 100·sin(θ), θ = 0…360° | closed loop, distance ≈ 3142 m ± 5, gain ≈ 200 ± 10, loss ≈ 200 ± 10, ele 900–1100 |
   | `with_pause.gpx` | 301 points moving north at 3 m/s (1 s apart), then 120 points standing still (±0.5 m deterministic jitter), then 300 moving | one pause of ≈ 120 s; moving time ≈ 600 s ± 10 |
   | `garmin_ext.gpx` | 60 points (1 s); Garmin TrackPointExtension v1 with `gpxtpx:hr` 120…179 and `gpxtpx:cad` 80; a plain `<power>` element 200…259 in `<extensions>`; `<trk><name>Ext Test</name><type>running</type>` | sensors hr, cad, power present |
   | `multi_segment.gpx` | two `<trkseg>` of 50 points each, a 300 s time gap between them | segment ids 0 and 1 |
   | `no_time.gpx` | 50 points, no `<time>` | `has_time` False |
   | `no_ele.gpx` | 50 points, times, no `<ele>` | elevation all NaN |
   | `spike.gpx` | `straight_line` with point 50 moved 5 km east | the outlier is removed by cleaning |
   | `minimal.gpx` | exactly 2 points 10 m apart, 5 s apart | smallest valid track |
   | `empty.gpx` | valid GPX with no points | reader raises `ValueError` |
   | `route_only.gpx` | `<rte>` with 20 `<rtept>`, no `<trk>` | reader falls back to the route |
   | `naive_time.gpx` | 10 points with times lacking `Z` | times treated as UTC |

6. **Shared test helpers** in `tests/conftest.py` (pure numpy; no dependency on unimplemented modules):
   * fixtures `fixtures_dir` → `Path`, and `demo_gpx` → repo-root `demo.gpx`, calling
     `pytest.skip("demo GPX not present")` if missing.
   * `make_track(n=601, dt=1.0, speed=3.0, heading_deg=0.0, lat0=47.37, lon0=8.45, ele0=500.0, climb_per_m=0.05,
     pause=None, hr=True, activity_type="running") -> Track` — straight line at constant speed; `pause=(i0, i1)`
     keeps points i0..i1 at the same position; ele rises `climb_per_m` m per metre travelled; hr = 120 + 0.1·i.
   * `make_metrics(track) -> Metrics` — simple formulas: cumulative equirectangular distance, speed = Δdist/Δt
     (first value copied), `ele_m = track.ele`, gain/loss from positive/negative steps, grade from Δele/Δdist,
     vspeed from Δele/Δt × 3600, heading from atan2 of steps, `moving = speed > 0.3`, moving time cumulative,
     summary filled consistently.
   * `make_frames(track, metrics, n_frames=90, fps=30) -> list[FrameState]` — linear mapping frame → track time,
     values by `np.interp`, `phase=Phase.MAIN`, `utc = start_time + track_time`.
   * `flat_sampler(lat, lon) -> np.full_like(lat, 500.0)` and `hill_sampler(lat, lon)` = 500 + 300·exp(−d²/(2·800²))
     where d is the distance in metres from (47.375, 8.455); both returned as pytest fixtures.

7. **Contract snapshot**
   * `scripts/snapshot_contracts.py`: imports every module listed in 02-module-api.md plus the four contract files;
     records public functions (`str(inspect.signature(f))`), public classes (their public methods incl. `__init__`,
     and dataclass field names with annotation strings), and module-level names declared in 02-module-api.md;
     writes `tests/contract_snapshot.json` (sorted keys, indent 2). Skip `cli` command functions except
     `parse_set_options` and `main`.
   * `tests/test_contracts.py`: rebuilds the same dict in memory (import the function from the script via `runpy`
     or a shared helper in `tests/contract_tools.py`) and asserts equality, printing a readable diff on failure.

8. **Tests for this WP**
   * `tests/test_config.py`: defaults validate; `VideoConfig().size() == (1920, 1080)`; vertical → (1080, 1920);
     `draft` preset on landscape → (640, 360) and fps 10; `load_config(presets=["vertical", "draft"])` → (360, 640);
     YAML file + overrides precedence; unknown key → `pydantic.ValidationError`; unknown preset → `KeyError`.
   * `tests/test_models.py`: construct each dataclass; `len(Track)`; `Phase("hold") is Phase.HOLD`.
   * `tests/test_helpers.py`: `make_track` / `make_metrics` / `make_frames` give consistent shapes and monotonic arrays.
   * `tests/test_smoke.py`: every module imports; `uv run --frozen gpxflyover version` exits 0 (`subprocess`).
   * `tests/test_fixtures.py`: every fixture file exists and is well-formed XML (stdlib `xml.etree`).

## Verify
```bash
uv sync
uv run --frozen python tests/fixtures/make_fixtures.py
uv run --frozen python scripts/snapshot_contracts.py
uv run --frozen pytest -q
uv run --frozen ruff check . && uv run --frozen ruff format --check .
uv run --frozen gpxflyover version
```

## Definition of done
All commands above succeed; every module in 02-module-api.md exists with exact signatures; the contract files match
01-contracts.md character for character (apart from formatting by ruff); fixtures and helpers exist; report lists
the installed versions of numpy, scipy, pillow, playwright, pydantic and the Python version.

## Pitfalls
* `uv init` without `--vcs none` would create a git repository; the user has not agreed to git yet.
* Use `uv run --frozen` after the lock exists, so parallel agents never rewrite `uv.lock`.
* Pydantic v2: `Field(default, ge=…)`; `model_validate`, not `parse_obj`.
* Keep `from __future__ import annotations` at the top of every module (stable signature strings in the snapshot).
