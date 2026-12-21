# WP-20 — End-to-end verification, tuning, README

**Wave 5 · orchestrator-led · Haiku agents only for the files below and for focused fix-ups**

## Goal
Prove v1 on the demo track with real 3D data: every provider × format as a short draft clip, one full-quality
60 s render, the photo feature, visual QA, measured performance, and the user-facing README. Ends with gate G5.

## Files (Haiku agents, one prompt each)
* `scripts/make_demo_photos.py` — `uv run --frozen python scripts/make_demo_photos.py GPX OUT_DIR [--count 3]`:
  reads and cleans the GPX, picks points at 25 / 50 / 75 % of the distance (evenly spaced for other counts), writes
  1600×1200 JPEGs (sky-to-green gradient, big text "Photo k", the coordinates) with EXIF DateTimeOriginal in the
  track's local time plus OffsetTimeOriginal, and GPS of the point moved 10 m east. Uses gpxflyover modules + Pillow.
* `tests/test_e2e_demo.py` — `@pytest.mark.cesium` + `slow`, `demo_gpx` fixture: `pipeline.render` with presets
  `draft`, provider `swisstopo`, `duration_s=3`, labels on, `work_dir` in `tmp_path` → 30 frames at 640×360; the
  middle frame's mean brightness is between 20 and 235; `incomplete_frames == []`; attribution contains "swisstopo".
* `README.md` — update, see step 8.
* Fix-ups: one focused prompt per problem, naming the file(s), the symptom (frame, screenshot path, log lines), the
  expected result, and the test to add. Same protocol and report format as every WP.

## Steps (orchestrator)
1. **Pre-flight.** `uv run --frozen pytest -q`, then `uv run --frozen pytest -m "cesium" -q`; `uv run --frozen
   gpxflyover doctor` (WebGL must not be SwiftShader unless G0 accepted it); `uv run --frozen gpxflyover info
   demo.gpx` matches PLAN.md §1.2 (1,198 points, ≈ 11.7 km, gain ≈ 350 m, hr, cad ×2, running).
2. **Draft matrix** — 9 clips of 10 s (google3d uses 3 sessions of the account's quota; see G5 prep):
   ```bash
   mkdir -p out/review
   for p in swisstopo cesium google3d; do for f in landscape vertical square; do
     uv run --frozen gpxflyover render demo.gpx --provider $p --format $f --preview --duration 10 \
       -o out/demo_${p}_${f}_draft.mp4
   done; done
   ```
   Long renders go in the background (Bash `run_in_background`); wait for the completion notice.
3. **Photo clip.** `uv run --frozen python scripts/make_demo_photos.py demo.gpx out/demo_photos`;
   then render `--provider swisstopo --format vertical --preview --duration 20 --photos out/demo_photos`. Expect
   three holds with orbit shots, cards fading in and out, pins on the route (the active one enlarged).
4. **Full render.** `uv run --frozen gpxflyover render demo.gpx --provider swisstopo --format
   landscape -o out/demo_swisstopo_landscape.mp4` (standard quality, 60 s, 1,800 frames; ≈ 10–45 min). Then
   `uv run --frozen gpxflyover compose <run dir> --set hud.units=imperial -o out/demo_imperial.mp4` to prove the
   HUD-only path (seconds to minutes, no browser).
5. **Visual QA** of every clip: extract frames with `ffmpeg -v error -ss <t> -i <clip> -frames:v 1
   out/review/<name>_<t>.png` at 10 %, 50 % and 90 %, plus 5 consecutive raw frames around one shot boundary from
   `camera.json`; look at each image (Read tool). Checklist:
   * terrain clearly 3D with imagery; no black, grey or blurry frames; no missing tiles
     (`incomplete_frames` empty);
   * the track lies on the ground (not floating, not buried), travelled part coloured, remaining part dimmed,
     marker visible at the head of the line;
   * camera above terrain, horizon level, the athlete in frame, no jumps between consecutive frames, transitions
     smooth, shots varied (auto mode);
   * real sun: plausible shadow direction and length for the time of day (December morning → long shadows);
   * labels readable, not cluttered, hidden behind ridges; photo pins visible;
   * HUD: values plausible against `info` (pace ≈ 5:15 /km, HR 108–191, cadence ≈ 154 spm), nothing cut off,
     readable at the format's size, credits never covered, layout right for each format;
   * attribution visible in every frame (Cesium ion / imagery, Google logo, © swisstopo).
6. **Tuning.** Adjust defaults where QA shows problems: camera (`auto_range_m` factor 0.18, `pitch_deg`, `fov_deg`,
   `transition_s`, shot durations), track width, label distances, shadow darkness, HUD sizes, colour-map ranges.
   Contract defaults (`config.py`) are changed by the orchestrator; module internals go to a fix-up agent. Re-render
   only the affected draft clips.
7. **Performance record** (from each manifest's `render_stats` and wall clock): ms per frame per provider and quality,
   compose + encode time, run-directory size. Put the table in STATUS.md and README.
8. **README** (Haiku agent; the file exists since Wave 0, so update it rather than rewrite it): remove the
   "planned" markers, add the measured numbers and one review frame per format (if the user agrees to commit
   images), and make sure it covers: what it does; install (`uv sync`, `uv run playwright install chromium`, `.env`
   from `.env.example`); quick start (`info`, `render --preview`, full render, `still`, `compose`); providers (when
   to use which, keys, quotas); formats and presets; configuration reference (every section of `config.py`, the
   `--set` syntax); photos (EXIF time/GPS, `time_offset_s` for a wrong camera clock); resume and run directories;
   troubleshooting (SwiftShader, tile timeouts, swisstopo outside Switzerland, Google quota); licensing and
   attribution (PLAN.md §9, "© OpenStreetMap contributors"); privacy (Overpass receives the track's bounding box,
   tile servers see the area being rendered; `--no-labels` avoids Overpass; GPX files are git-ignored).
9. **Gate G5.** Full `pytest` (default and `-m cesium`), ruff clean, contract test green, every QA item passed or
   accepted by the user, README reviewed, STATUS.md final. Show the user the full render and one vertical draft
   (SendUserFile) and propose a checkpoint commit (only with their OK).

## Done when
All nine draft clips, the photo clip, the full landscape render and the imperial recompose exist and pass QA; the
performance table and README are written; G5 is recorded in STATUS.md.

## G5 prep (orchestrator, after gate G4)

* Privacy (orchestrator rule): demo renders and tests do not query Overpass around the demo route unless the user
  agrees; they use `--no-labels` / `labels.enabled = false`. Labels on a real render are checked on a synthetic track
  inside the fixed public test bbox (47.34, 8.47, 47.36, 8.50). Nothing prints or logs the demo's coordinates:
  `info` on the demo is shown without its "Bounding box" row. Review images of the demo are committed only if the
  user agrees (step 8). Decided 2026-12-21: the user allowed labels on demo renders (Overpass receives the demo's
  bounding box; tests keep labels off), and the README images come from a public route instead of the demo.
* `scripts/make_demo_photos.py`: the image text is "Photo k" and the local time (HH:MM), never coordinates; the
  script prints file names, local times and the share of the distance, never coordinates. Add
  `tests/test_make_demo_photos.py` (synthetic `climb_loop.gpx`: the photos read back with `read_photo_meta` and are
  matched by GPS at about 25 / 50 / 75 % of the distance).
* `tests/test_e2e_demo.py`: labels off; the same checks also run on the synthetic `climb_loop.gpx`, so a real-render
  test exists without the demo file; a rerun must open no renderer. Agents run only
  `pytest tests/test_e2e_demo.py -m cesium`, never google3d tests.
* google3d: the user approved about three Google 3D Tiles sessions for G5 (one 10 s draft per format, 2026-12-21).
  Only the orchestrator renders google3d, once per format. Quota limits differ by plan (no number in the docs).
* Polish from G4 (fix-up, `cli.py` + `tests/test_cli.py`): `info` printed the track-cleaning INFO log line above its
  table; it now keeps INFO logs quiet unless `-v` and shows "kept M of N points" as a table row.
* README (step 8) also covers: Overpass outages (a render with labels can wait about 3.5 minutes, then continues
  without labels; `doctor` shows Overpass as ⚠; `--no-labels` skips it), exit code 130 and resume after Ctrl-C, and
  the measured numbers.
* Camera heights (G3 note): at G5 the orchestrator compares rendered camera heights with the planned ones on the demo
  (a scratch copy of the web page exposes the viewer, as at G3).

## G5 results (2026-12-21)

* Checks: 618 offline tests, ruff and format clean; browser suite without google3d (see STATUS.md, gate log).
* Draft matrix: 9 clips (3 providers × 3 formats, 10 s, 100 frames each), 0 incomplete frames, 20 labels, credits
  of each provider in every frame. ms per frame: swisstopo 75 / 67 / 60, cesium 91 / 64 / 58, google3d 112 / 108 /
  85 (16:9 / 9:16 / 1:1); google3d spends about 35 s per clip on its first tiles.
* Photo clip (swisstopo, 9:16, 20 s, three sample photos): two shown, one dropped by `photos.min_gap_s`; holds,
  cards, pins and orbit shots correct. The drop is now logged (WP-20d).
* Full render (swisstopo, 16:9, standard, 60 s): 1,800 frames, 126 ms per frame, 5.4 min in all, MP4 157 MB, run
  directory 1.0 GB; imperial `compose` 91 s without a browser. Camera heights as planned (0.000 m difference),
  clearance at least 216 m.
* Problems found and fixed in this wave: labels lost on resume after an Overpass outage (labels.json, WP-20d);
  google3d track zigzag over forest canopy (smoothing, WP-20d); two renders at once broke on the shared browser
  profile (lock and fallback, WP-20f); 40-line Playwright call logs in CLI errors (WP-20f); colour noise on
  near-constant metrics (minimum spans, WP-20g); photos dropped without a message (WP-20d).
* README images: the Hardergrat (Interlaken Ost – Harder Kulm – Augstmatthorn – Tannhorn – Brienzer Rothorn, 25 km,
  OpenStreetMap paths, swisstopo heights, modelled times); five JPEGs in `docs/images/`. Details in STATUS.md,
  "Gate G5 decisions".
