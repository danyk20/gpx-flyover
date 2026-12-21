# WP-18 — Work directory, pipeline, resume

**Wave 4 · needs every module of waves 1–3 · the CLI (WP-19) builds on this API**

## Goal
Wire all modules into `render`, `render_still` and `recompose`: run directories keyed by a scene hash, resumable and
repairable frame rendering, HUD compositing and encoding, real-sun lighting with a darkness fallback. Fully tested
with the fake renderer (no browser, no network).

## Files you own
`src/gpxflyover/workdir.py`, `src/gpxflyover/pipeline.py`, `tests/test_workdir.py`, `tests/test_pipeline.py`

## `workdir.py`
* `scene_config(cfg)`: `data = cfg.model_dump(mode="json")`; keep only `SCENE_SECTIONS`; drop `RENDERER_IGNORED`
  keys from `renderer` and `VIDEO_IGNORED` keys from `video`. HUD and `work_dir` are not part of it, so HUD and
  encoding changes never invalidate frames.
* `scene_hash(gpx_path, cfg, photo_paths=())`: sha256 over `json.dumps(scene_config(cfg), sort_keys=True)`, then the
  GPX bytes, then for each photo path (sorted) `f"{name}:{size}:{int(mtime)}"`; hex digest.
* `paths_for_root(root)`: `RunPaths(root, root / "frames", root / "manifest.json", root / "camera.json",
  root / "render.log")`. `run_paths(work_dir, gpx_path, h)`: `paths_for_root(work_dir / f"{stem}-{h[:10]}")` where
  `stem` = the GPX stem with every run of characters outside `[A-Za-z0-9_.-]` replaced by `_`, cut to 40
  characters. Neither creates anything.
* `frame_path(paths, i, ext)`: `frames_dir / f"{i:06d}.{ext}"`.
* `missing_frames(paths, n, ext)`: indices whose file is absent or empty; deletes stale `*.tmp` files first.
* `write_manifest(paths, data)`: creates `root`, JSON with `indent=2, sort_keys=True, default=str`, atomic (tmp +
  `os.replace`). `read_manifest(paths)`: dict; missing file → `{}`; invalid JSON → warning and `{}`.

Manifest keys: `version` (1), `gpx_path` (absolute), `scene_hash`, `config` (`cfg.model_dump(mode="json")`),
`photo_paths`, `width`, `height`, `fps`, `n_frames`, `frame_ext`, `backend`, `provider`, `status`
(`"rendering"` → `"frames_done"` → `"encoded"`), `incomplete_frames` (sorted ints), `attribution`, `webgl`,
`render_stats` (`frames_rendered`, `mean_ms`, `max_ms`, `seconds`), `lighting_mode_used`, `outputs` (list of paths).

## `pipeline.py`
Logger `logging.getLogger("gpxflyover.pipeline")`. Every progress callback is `on_progress(stage, done, total)`;
stages in order: `"prepare"`, `"scene"`, `"camera"`, `"render"`, `"repair"`, `"compose"`.

### `prepare(gpx_path, cfg, *, fetch_labels=True)`
1. `raw = read_gpx(gpx_path)`; `track = clean_track(raw)`; `metrics = compute_metrics(track, cfg.metrics)`.
2. `tz = resolve_timezone(cfg.lighting.timezone, float(track.lat[0]), float(track.lon[0]))`.
3. Photos (only if `cfg.photos.folder`): `read_photo_meta` for each `find_photos(folder)` path (a failing file →
   warning, skipped); `photos = match_photos(metas, track, tz, cfg.photos)`; then
   `movement_s = max(1.0, duration_s − len(photos) · hold_s)` and
   `photos = thin_photos(photos, min_gap_s · track.t[-1] / movement_s)` (video seconds → track seconds); while
   `len(photos) · hold_s > 0.5 · duration_s`: `photos = photos[::2]` with a warning. `holds = make_holds(photos, hold_s)`.
4. Labels (only if `fetch_labels and cfg.labels.enabled and cfg.labels.max_labels > 0`):
   `bb = bbox(track.lat, track.lon, margin_m=cfg.labels.max_distance_m)`;
   `fetch_osm_labels(bb, cfg.labels.kinds, cfg.labels.overpass_url, cfg.work_dir / "cache")` →
   `select_labels(…, cfg.labels.max_labels, cfg.labels.max_distance_m)`.
5. `timeline = build_timeline(track, metrics, cfg.video, cfg.timeline, holds)`;
   `frames = build_frame_states(track, metrics, timeline, photo_display_s=cfg.photos.display_s)`.

### Lighting
* `_solar_elevation_deg(utc, lat, lon) -> float` (private), approximate USNO formulas (±0.5°):
  ```
  d = (utc − 2000-01-01T12:00Z) in days;  g = 357.529 + 0.98560028 d;  q = 280.459 + 0.98564736 d
  L = q + 1.915 sin g + 0.020 sin 2g;  e = 23.439 − 0.00000036 d            (all degrees)
  ra = atan2(cos e · sin L, cos L);  dec = asin(sin e · sin L)
  gmst_h = (18.697374558 + 24.06570982441908 d) mod 24;  H = gmst_h · 15 + lon − ra
  elevation = asin(sin φ sin dec + cos φ cos dec cos H)                     (φ = lat)
  ```
* `_effective_lighting(cfg_lighting, prepared) -> LightingConfig`: mode `"real"` with timestamps, and the sun below
  2° at the first, middle and last frame (at the track's first point) → warning ("activity in darkness, using fixed
  <time> local lighting") and a copy with `mode="fixed"`; otherwise unchanged.
* `lighting_utc(state, cfg, tz, start_utc)`: `"off"` → None; `"real"` → `state.utc`, or the fixed time if that is
  None; `"fixed"` → the local date of `start_utc` in `tz` (or the constant reference date 2025-06-21 when
  `start_utc` is None) at `cfg.fixed_local_time` in `tz`, converted to UTC (`tz` None → UTC).

### `build_scene(prepared, renderer, cfg)`
`surface = renderer.sample_heights(track.lat, track.lon)`; `SceneSpec(lat, lon, height_m=surface +
cfg.renderer.track_offset_m, segment, colors_rgba=track_colors(track, metrics, cfg.track_style.color_by),
labels, label_heights_m=renderer.sample_heights(label lats, label lons) or None, photos,
photo_heights_m=surface[[p.point_index for p in photos]] or None, start_utc=track.start_time)`.

### `make_renderer(cfg, width, height, cache_dir)`
`backend == "fake"` → `FakeRenderer(width, height)`; else import `CesiumRenderer` inside the function (keeps
Playwright out of fast paths) and return `CesiumRenderer(cfg.renderer, cfg.lighting, cfg.track_style, width,
height, cache_dir, cfg.video.jpeg_quality)`.

### Camera (private `_camera_poses(paths, prepared, renderer, cfg, w, h, scene_hash, reuse)`)
If `reuse` and `camera.json` exists with the same `scene_hash` and `n_frames` → load the poses (resumed renders keep
the exact path already filmed). Otherwise: `lat, lon` of the frames; `heading = path_heading(lat, lon, fps,
cfg.camera)`; `shots = make_shot_list(F, fps, cfg.camera, heading, _hold_ranges(timeline))` if `cfg.camera.mode ==
"auto"` else None; `poses = plan_camera(prepared.frames, cfg.camera, renderer.sample_heights, w, h, shots)`; write
`camera.json` = `{"scene_hash", "n_frames", "shots": [{type, start_frame, end_frame, params}], "poses": [asdict]}`.
`_hold_ranges(timeline)`: `(f0, f1)` for every maximal run of `Phase.HOLD` frames (f1 exclusive).

### `render(gpx_path, out_path, cfg, *, renderer_factory=None, resume=True, clean_frames=False, on_progress=None)`
1. `w, h = cfg.video.size()`; photo paths; `hsh = scene_hash(...)`; `paths = run_paths(cfg.work_dir, gpx_path, hsh)`;
   create `frames_dir`; add a `logging.FileHandler(paths.log_path)` to the `"gpxflyover"` logger (removed in
   `finally`).
2. `prepared = prepare(gpx_path, cfg)`; `F = timeline.n_frames`; for the cesium backend
   `check_coverage(cfg.renderer.provider, bbox(track.lat, track.lon))` (before any browser starts).
3. `resume=False` → delete all frame files, `camera.json` and the manifest of this run directory first.
4. `todo = sorted(set(missing_frames(paths, F, ext)) | set(manifest.get("incomplete_frames", [])))`. Write the
   manifest (`status="rendering"`).
5. If `todo` is empty, log "all frames present" and skip to step 7 **without opening a renderer**.
6. `with (renderer_factory or make_renderer)(cfg, w, h, cfg.work_dir / "cache") as r:` `scene = build_scene(…)`,
   `r.load_scene(scene)`; poses (camera section above, `reuse=resume`); `marker_h = np.interp(timeline.track_time_s,
   track.t, scene.height_m)` (keeps the marker exactly on the drawn line); `lighting = _effective_lighting(…)`.
   For each `f` in `todo`: `FrameRenderSpec(f, poses[f], st.point_index, st.lat, st.lon, marker_h[f],
   lighting_utc(st, lighting, tz, track.start_time), [st.active_photo] if st.active_photo is not None and
   st.photo_alpha > 0 else [])` → `r.render_frame(spec, frame_path(...))`; collect `RenderStats`; every 50 frames
   update the manifest. Then the **repair pass**: re-render every frame that was not `complete` (tiles still loading, or the camera moved) once; those
   still incomplete stay in `incomplete_frames` (warning with the count). Store `attribution()`, `webgl_info()` if the
   renderer has it, render stats, `lighting_mode_used`; `status="frames_done"`. Any exception while rendering →
   manifest saved in `finally`, then `PipelineError(f"rendering failed at frame {f}: {exc}")` from the original.
7. Compose and encode (private `_compose_and_encode`, shared with `recompose`): every frame file must exist
   (`PipelineError` listing the first missing ones); compositor `None` if `cfg.hud.enabled` is False, else
   `HudCompositor(layout_for(cfg.video.format), build_hud_context(track, metrics, photos, cfg.hud, w, h, tz),
   enabled)` with `enabled` exactly as in WP-16; `FfmpegWriter` to `<stem>.partial.mp4` next to `out_path`
   (`log_path=paths.root / "ffmpeg.log"`, codec/crf/preset from `cfg.video`); `compose_frames(…, workers=min(4,
   os.cpu_count() or 1))`; then `os.replace` to `out_path`; `probe_video` and a warning if the frame count differs.
8. Manifest `status="encoded"`, append `out_path` to `outputs`; `clean_frames` → `shutil.rmtree(frames_dir)`.
   Return `out_path`.

### `render_still(gpx_path, out_png, cfg, at, *, renderer_factory=None)`
`0 ≤ at ≤ 1` (fraction of the video) else `ValueError`. `prepare`; frame `f = round(at · (F − 1))`; open the
renderer, build and load the scene, plan the camera for all frames (no camera.json), render frame `f` to a PNG in a
`tempfile.TemporaryDirectory()`; composite the HUD (if enabled) and save `out_png`. Touches no run directory.

### `recompose(run_dir, out_path, cfg=None, *, on_progress=None)`
`paths = paths_for_root(run_dir)`; empty manifest → `PipelineError("not a gpxflyover run directory")`;
`base = AppConfig.model_validate(manifest["config"])`; `cfg = cfg or base`; if `scene_config(cfg) !=
scene_config(base)` → `PipelineError` naming the differing sections and saying to run `render` instead;
`prepare(Path(manifest["gpx_path"]), cfg, fetch_labels=False)` (missing GPX → `PipelineError`); `n_frames` must match
the manifest; then `_compose_and_encode`. Never opens a renderer.

## Tests
Config for tests: `load_config(presets=["draft"], overrides={"renderer": {"backend": "fake"}, "video":
{"duration_s": 4, "fps": 10}, "labels": {"enabled": False}, "work_dir": str(tmp_path / "work")})`, GPX
`tests/fixtures/climb_loop.gpx`. Use a small `CountingRenderer(FakeRenderer)` in the test file that counts
`open`/`render_frame` calls and can report `tiles_loaded=False` for chosen frames on their first N calls.

`tests/test_workdir.py`
* `scene_hash` is stable; changes with GPX bytes, `camera.seed`, `video.fps`, a photo's mtime; unchanged with
  `hud.units`, `renderer.headless`, `video.crf`. `run_paths` name = sanitised stem + 10 hex characters.
* `missing_frames` with some files present, an empty file (missing) and a stale `.tmp` (deleted, ignored).
* Manifest round trip; no `.tmp` left behind; missing → `{}`; garbage JSON → `{}`.

`tests/test_pipeline.py`
* `prepare`: 40 frames, no holds, no labels; with a photos folder holding one JPEG whose EXIF time is
  `2026:06:01 10:06:00` with offset `+02:00` (built like in WP-13's tests; copy the helper, do not import it) → one
  photo matched by time near track time 360 s, HOLD frames present.
* `lighting_utc`: `"off"` → None; `"real"` → `state.utc`; `"fixed"` with Europe/Zurich, start
  `2026-12-18T08:53:46Z`, `"11:00"` → `2026-12-18T10:00:00Z`; `"real"` with `utc=None` → the fixed time.
* `_solar_elevation_deg` at (47.37, 8.45): 2026-06-21 11:28Z → 66 ± 1.5; 2026-12-18 09:00Z → 12 ± 1.5;
  2026-12-18 22:00Z → < 0. `_effective_lighting` switches a 22:00Z December track to `"fixed"`.
* `render` end-to-end: the MP4 exists; `probe_video` → 640×360, 10 fps, 40 frames; manifest `status == "encoded"`;
  `camera.json` has 40 poses; progress stages appear in the canonical order (`repair` only when needed).
* Resume: a second `render` opens no renderer and renders 0 frames; after deleting 5 frames exactly those 5 are
  rendered; `resume=False` renders all 40.
* Repair: frame 3 incomplete once → rendered twice, final manifest `incomplete_frames == []`; always incomplete →
  `[3]`, and the next resume renders frame 3 again.
* With the photo folder and `duration_s=20` (the director keeps videos under 14 s to chase/overview only):
  `camera.json` shots contain an `orbit` covering the hold frames.
* `clean_frames=True` removes the frames directory. A renderer raising on frame 10 → `PipelineError`, frames 0–9
  stay, and a resumed run renders only 10–39.
* `recompose` with `hud.units="imperial"` writes a new MP4 without opening a renderer; with `camera.seed=3` →
  `PipelineError`; a random folder → `PipelineError`.
* `render_still(at=0.5)` → PNG 640×360; `at=1.5` → `ValueError`.
* `@pytest.mark.slow` with `demo_gpx`: `prepare` with default config gives 1,800 frames; the camera plan over the fake
  renderer has no NaN and stays ≥ `min_clearance_m − 0.5` above `default_height_fn`.

## Verify
```bash
uv run --frozen pytest tests/test_workdir.py tests/test_pipeline.py -q
uv run --frozen pytest tests/test_pipeline.py -m slow -q
uv run --frozen pytest -q            # whole suite: report failures in other modules, do not fix them
uv run --frozen ruff check src/gpxflyover/workdir.py src/gpxflyover/pipeline.py tests/test_workdir.py tests/test_pipeline.py
```

## Integration notes
You are the first WP that calls every module. If another module's behaviour blocks you (wrong shape, exception on
valid input), do not edit it: add a failing test that shows the problem, mark it `xfail(strict=True,
reason="WP-xx: …")`, work around it locally if trivial, and list it under "Contract issues" in your report. The
orchestrator fixes cross-module problems.

## G4 prep (orchestrator, after gates G2 and G3)
* Camera heading: pass `moving=_moving_mask(prepared.frames)` to `path_heading`, where `_moving_mask` (private) is
  True for frames with `phase == Phase.MAIN` and `speed_mps >= 0.5`; a GPS pause then keeps the heading it had
  instead of following position jitter. Test it on a few hand-made states.
* Progress for the camera stage: `on_progress("camera", 0, 1)` before planning and `(1, 1)` after (planning the demo
  with director and occlusion on swisstopo took 3–18 s at G3).
* Frame files use `cfg.video.frame_ext` (default `"jpg"`); both renderers pick the image format from the suffix and
  write atomically (`.tmp` + `os.replace`), so a crash never leaves a half-written frame.
* Wrap only `Exception` subclasses into `PipelineError`. `KeyboardInterrupt` must propagate unchanged; the `finally`
  block still saves the manifest and the `with` block still closes the renderer (and its browser).
* The slow demo test calls `prepare(demo_gpx, cfg, fetch_labels=False)`: tests never query Overpass around the user's
  route. No test opens a browser or uses the network.
