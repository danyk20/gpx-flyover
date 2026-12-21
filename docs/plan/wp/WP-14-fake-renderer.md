# WP-14 — Fake renderer (test double)

**Wave 2 · needs WP-03 · used by WP-18 and WP-19 tests and for fast offline previews**

## Goal
A `Renderer` that needs no browser or network: analytic terrain heights and a simple pinhole projection drawn with
Pillow. It makes the whole pipeline testable end-to-end in CI, and its frames are good enough to judge camera
motion by eye.

## Files you own
`src/gpxflyover/render/fake.py`, `tests/test_fake_renderer.py`

## Behaviour
* `default_height_fn(lat, lon) = 500 + 80 · sin(lat · 900) · cos(lon · 700)` (degrees in, metres out; smooth hills).
* `__init__`: store size and `height_fn or default_height_fn`; `open()`/`close()` just set a flag (idempotent);
  `sample_heights` returns `np.asarray(height_fn(lat, lon), dtype=float64)` with the input shape.
* `load_scene(scene)`: keep the `SceneSpec`.
* `render_frame(spec, out_path)`:
  1. ENU of all track vertices, labels and the marker relative to the camera (`geodetic_to_enu`, origin = camera).
  2. Camera basis from pose heading h and pitch p: forward `f = (sin h cos p, cos h cos p, sin p)`,
     right `r = (cos h, −sin h, 0)`, up `= r × f`.
  3. Camera coordinates `x = v·r`, `y = v·up`, `z = v·f`; keep points with `z > 1 m`.
     Focal length `fpx = (max(W, H) / 2) / tan(fov / 2)` (the fov spans the larger dimension, as in Cesium);
     screen `sx = W/2 + fpx · x / z`, `sy = H/2 − fpx · y / z`.
  4. Draw: vertical sky gradient (top (70, 120, 180) → horizon (190, 210, 230)) above the projected horizon and a
     flat green-grey ground below it (horizon row from the pitch: `H/2 − fpx · tan(−p)`, clipped); the remaining
     track (white alpha 120, width 3); the travelled part `0..point_index` plus the marker (per-vertex colours if
     `colors_rgba` is set, else orange (255, 107, 53)); the marker as a circle (radius 8, white outline); label names
     as small text; photo pins as small squares; top-left text `"FAKE #<index> <shot>"`.
     Split polylines where points fall behind the camera.
  5. Atomic write (`.tmp` + `os.replace`), JPEG quality 90 or PNG by suffix.
  6. Return `RenderStats(spec.index, wall_ms, 1, True)`.
* Output must be deterministic: same inputs → byte-identical files.

## Tests (`tests/test_fake_renderer.py`)
* `sample_heights` keeps the shape, is finite, and equals `default_height_fn`.
* Pose 500 m south of the track start, 400 m above it, heading 0, pitch −35 (computed in the test with
  `geo.destination_point`): the image has the expected size; the orange marker's pixel centroid lies within the middle
  40 % of the width; travelled pixels exist once `point_index > 10`.
* A pose looking away from the track (heading 180) renders without error and shows no orange pixels.
* Same inputs twice → identical bytes; `.png` and `.jpg` both work; works as a context manager.

## Verify
```bash
uv run --frozen pytest tests/test_fake_renderer.py -q
uv run --frozen ruff check src/gpxflyover/render/fake.py tests/test_fake_renderer.py
```
