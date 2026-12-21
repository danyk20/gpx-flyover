# WP-19 — CLI, presets, doctor

**Wave 4 · runs in parallel with WP-18 and uses only its fixed signatures (`gpxflyover.pipeline`, `workdir`)**

The CLI calls the pipeline as `pipeline.render(...)` etc. (module attribute access, `from gpxflyover import
pipeline`), so tests can `monkeypatch` those functions while WP-18 is still being written.

## Goal
A friendly Typer + rich command line: `render`, `still`, `info`, `compose`, `doctor` (plus the existing `version`),
consistent config handling, clear errors, live progress bars.

## Files you own
`src/gpxflyover/cli.py`, `src/gpxflyover/__main__.py`, `tests/test_cli.py`

## Global behaviour
* `app = typer.Typer(no_args_is_help=True, add_completion=False, help=…)`; a callback with `-v/--verbose`
  (DEBUG instead of INFO). `main()` configures logging with `rich.logging.RichHandler(show_path=False)` on the
  `"gpxflyover"` logger and calls `app()`.
* Errors from `PipelineError`, `ProviderError`, `EncoderError`, `FileNotFoundError`, `ValueError`, `KeyError`
  (unknown preset) and `pydantic.ValidationError` → one red line `error: …` on stderr, exit code 1; the traceback
  only with `--verbose`. Unknown option values are Typer's job (exit code 2).
* Before anything that needs tokens, load `.env` from the current directory (`dotenv.load_dotenv()`, existing
  environment wins). Never print token values; `doctor` prints only "set" / "missing".

## Config options (shared by `render` and `still`; one private helper builds the config)
| Option | Meaning |
|---|---|
| `--config PATH` | YAML file |
| `--preset NAME` (repeatable) | presets in order (`available_presets()`) |
| `--format landscape\|vertical\|square` | `video.format` |
| `--provider cesium\|swisstopo\|google3d` | `renderer.provider` |
| `--backend cesium\|fake` | `renderer.backend` (hidden from help; for tests and quick previews) |
| `--quality draft\|standard\|high` | `renderer.quality` |
| `--duration SECONDS`, `--fps N` | `video.duration_s`, `video.fps` |
| `--photos DIR` | `photos.folder` |
| `--no-labels` | `labels.enabled = False` |
| `--camera auto\|chase\|side\|front\|orbit\|overview` | `camera.mode` |
| `--units metric\|imperial` | `hud.units` |
| `--title TEXT` | `hud.title` |
| `--preview` | adds the `draft` preset after the `--preset` ones |
| `--headed` | `renderer.headless = False` (debugging) |
| `--set KEY=VALUE` (repeatable) | any field, e.g. `--set camera.pitch_deg=-40`, applied last |

Precedence: defaults ← presets (`--preset`…, then `draft` for `--preview`) ← `--config` file ← the flags above ←
`--set`. Build `overrides` only from options that were given (Typer `None` defaults), `deep_merge` the `--set` dict
on top, call `load_config(path, presets=…, overrides=…)`.

## `parse_set_options(items)`
`"a.b.c=value"` → `{"a": {"b": {"c": yaml.safe_load(value)}}}` (so `24` → int, `true` → bool, `[x, y]` → list,
`null` → None, `""` → None); items merge with `deep_merge`; `work_dir=out/w` works (top-level key). No `=`, an empty
key or an empty path part → `ValueError` naming the item (the command turns it into a `typer.BadParameter`).

## Commands
* `render GPX [-o OUT] [config options] [--no-resume] [--clean]`: default `OUT` = `<gpx stem>_<format>.mp4` in the
  current directory. Prints a short header (track name, provider, format, size, fps, frames, run directory). rich
  `Progress` with one task per stage (`prepare`, `scene`, `camera`, `render`, `repair`, `compose`), fed by the
  `on_progress` callback (create a task the first time a stage reports; show done/total and elapsed time; ETA for
  `render`). At the end a summary table: output path, size, duration, frames, mean ms per frame, incomplete frames,
  attribution lines (from the manifest), and the hint `gpxflyover compose <run dir>` for HUD-only changes.
* `still GPX --at VALUE [-o OUT.png] [config options]`: `VALUE` is a fraction (`0.5`) or seconds with suffix `s`
  (`30s` → `30 / duration`); outside [0, 1] → `typer.BadParameter`. Default `OUT` = `<stem>_still.png`.
* `info GPX [--photos DIR]`: no network, no browser. `read_gpx` → `clean_track` → `compute_metrics` (default
  config) and a rich table: name, activity type, start (local time via `resolve_timezone("auto", …)`), elapsed and
  moving time, distance, gain/loss, min/max elevation, average and max speed (pace for running/walking/hiking via
  the `hud.units` formatters), average/max HR, average cadence (× multiplier), points, segments, sensors, bounding
  box and extent, timezone, which providers cover the track (`check_coverage`), automatic camera range
  (`auto_range_m`). With `--photos`: photos found, matched by GPS, matched by time, not placed.
* `compose RUN_DIR [-o OUT] [--config PATH] [--set KEY=VALUE]… [--no-hud]`: config = the manifest's config
  deep-merged with the file and `--set` values (and `hud.enabled = False` for `--no-hud`); no options → pass `None`.
  Calls `recompose`. Default `OUT` = `<run dir name>.mp4` in the current directory.
* `doctor [--provider P] [--no-browser] [--no-network]`: a table of checks with ✓ / ! / ✗:
  1. Python and gpxflyover versions.
  2. ffmpeg: path (`ffmpeg_exe()`), first line of `-version`; `libx264` and `h264_videotoolbox` in `-encoders`.
  3. Browser (skipped with `--no-browser`): launch Chromium with the configured `headless`, `browser_channel` and
     `browser_args`, read the WebGL vendor/renderer from a `webgl2` canvas via `WEBGL_debug_renderer_info`; ✗ with
     the hint `uv run playwright install chromium` if the launch fails; ! if the renderer contains "SwiftShader".
  4. Tokens: `CESIUM_ION_TOKEN`, `GOOGLE_MAPS_API_KEY` set or missing (! for missing ones the provider needs).
  5. Network (skipped with `--no-network`), HTTP GET with a 5 s timeout and a generic User-Agent: the CesiumJS file
     of the configured version, `https://api.cesium.com/`, swisstopo `layer.json`, one SWISSIMAGE tile, the Overpass
     `status` endpoint.
  6. HUD fonts found (`resolve_font_paths`).
  7. A note on the Google 3D Tiles quota: each `google3d` render starts one session, which counts against the
     Cesium ion or Google Maps Platform quota of the account (no number: limits differ by plan).
  Exit code 1 if any ✗ in ffmpeg or the browser, else 0.

`__main__.py`: `from gpxflyover.cli import main` and `main()`, so `uv run python -m gpxflyover` works too.

## Tests (`tests/test_cli.py`, `typer.testing.CliRunner`, `tmp_path`)
Unit tests (pipeline functions replaced with `monkeypatch` fakes that record their arguments):
* `--help` lists the six commands; `version` prints `0.1.0`.
* `parse_set_options`: nested keys, YAML typing, merging of two items for the same section, `work_dir=…`,
  each error case → `ValueError`.
* `render climb_loop.gpx --format vertical --provider swisstopo --duration 12 --no-labels --set camera.pitch_deg=-40`
  passes a config with exactly those values and `out_path == Path("climb_loop_vertical.mp4")`; `--preview` adds the
  draft preset after `--preset` ones; `--set` beats the flags; `--config` file values beat presets.
* A fake raising `PipelineError("boom")` → exit 1 and `error: boom`; `--set video.fps=abc` → exit 1 (validation
  error, no traceback); `--preset nope` → exit 1; `still --at 2` → exit code 2; `--at 30s` with a 60 s video →
  `at == 0.5`.
* `info tests/fixtures/climb_loop.gpx` (real modules from waves 1–2) → exit 0, output contains `3.1` (km) and
  `swisstopo`; a missing file → exit 1 and `error:` in the output.
* `doctor --no-browser --no-network` → exit code 0 or 1, output contains `ffmpeg`; never prints a token value
  (set `CESIUM_ION_TOKEN=secret-test-value` with `monkeypatch` and assert it is absent from the output).

Integration tests (real pipeline, `--backend fake`). Each starts with a helper that calls
`pipeline.prepare(<climb_loop>, cfg, fetch_labels=False)` and `pytest.skip`s on `NotImplementedError` (WP-18 not
merged yet); the orchestrator runs them for real at G4:
* `render climb_loop.gpx --backend fake --preview --duration 3 --no-labels --set work_dir=<tmp>/w -o <tmp>/a.mp4`
  → exit 0, the MP4 has 30 frames at 640×360 (`probe_video`); running it again renders no frames (resume).
* `still … --at 0.5` → a PNG of 640×360.
* `compose <run dir> --set hud.units=imperial -o <tmp>/b.mp4` → exit 0; `--set camera.seed=3` → exit 1 with a
  message containing `render`.

## Verify
```bash
uv run --frozen pytest tests/test_cli.py -q
uv run --frozen gpxflyover --help
uv run --frozen gpxflyover info tests/fixtures/climb_loop.gpx
uv run --frozen gpxflyover doctor --no-network
uv run --frozen ruff check src/gpxflyover/cli.py src/gpxflyover/__main__.py tests/test_cli.py
```

## G4 prep (orchestrator, after gates G2 and G3)
* HTTPS: Python's default TLS fails on this Mac (python.org build without CA certificates). Every `doctor` network
  check uses `urllib.request.urlopen(request, timeout=5, context=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT))`
  with the User-Agent `gpxflyover/<version>` (as `enrich/osm_labels.py` does).
* Ctrl-C during `render` or `still`: catch `KeyboardInterrupt` in the command, print
  `interrupted; run the same command again to resume` (render) or `interrupted` (still) on stderr and exit with code
  130. The pipeline's `with` block closes the renderer and its browser.
* Tests never load the repository's `.env`: every test that runs a command first does `monkeypatch.chdir(tmp_path)`
  and removes `CESIUM_ION_TOKEN` and `GOOGLE_MAPS_API_KEY` from the environment unless it sets a fake value itself.
* No test opens a browser or uses the network (`doctor` tests pass `--no-browser --no-network`).
