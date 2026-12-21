# WP-02 — GPX reader

**Wave 1 · needs WP-00**

## Goal
`read_gpx(path) -> RawTrack`: robust parsing of GPX 1.0/1.1 from Garmin, Strava, Suunto, Komoot, Wahoo and similar,
including sensor extensions.

## Files you own
`src/gpxflyover/io/gpx_reader.py`, `tests/test_gpx_reader.py`

## Algorithm
1. `path = Path(path)`; missing file → `FileNotFoundError(path)`.
2. Parse with `gpxpy.parse(open(path, encoding="utf-8"))`. Any gpxpy or XML error → `ValueError(f"invalid GPX file {path.name}: {err}")`.
3. Points: iterate `gpx.tracks` → `track.segments` → `segment.points`. The segment counter is global across tracks
   (track 1 segments 0, 1; track 2 starts at 2).
4. No track points → fall back to `gpx.routes` (each route = one segment; times usually missing).
   Still nothing → `ValueError("GPX contains no track or route points")`.
5. Per point → `RawPoint(lat=float, lon=float, ele=float | None, time=_utc(point.time), segment=…, sensors=…)`.
   `_utc`: `None` stays `None`; naive datetime → `replace(tzinfo=timezone.utc)`; aware → `astimezone(timezone.utc)`.
6. Sensors: `point.extensions` is a list of XML elements. Walk each with `.iter()`; local tag name =
   `tag.rsplit("}", 1)[-1].lower()`; if it is a key of `SENSOR_ALIASES` and `float(text.strip())` works, store it
   under the canonical key unless already set (first wins). This covers Garmin TrackPointExtension under any prefix
   (`gpxtpx:`, `ns3:` in the demo file), plain `<power>`, and `PowerInWatts`.
7. Metadata: `name` = first non-empty track name, else `gpx.name`, else `None`. `activity_type` = first non-empty
   track `type`, `strip().lower()`. `creator` = `gpx.creator`. `source` = path.

## Tests (`tests/test_gpx_reader.py`)
* Demo (`demo_gpx` fixture; skips if absent): 1,198 points; a non-empty `name`; `activity_type == "running"`;
  `creator == "Garmin Connect"`; first time `== datetime(2026, 12, 18, 8, 53, 46, tzinfo=timezone.utc)`; every point
  has `hr` and `cad`; min/max hr 108/191; all `segment == 0`; first `ele` ≈ 543.4.
* `garmin_ext.gpx`: hr, cad and power present on every point; first power 200; `activity_type == "running"`.
* `multi_segment.gpx`: segment ids `{0, 1}`, 100 points.
* `no_time.gpx`: all `time is None`. `no_ele.gpx`: all `ele is None`.
* `route_only.gpx`: 20 points. `naive_time.gpx`: tz-aware with `utcoffset() == timedelta(0)`.
* `empty.gpx` → `ValueError`; missing path → `FileNotFoundError`; a garbage file written to `tmp_path` → `ValueError`.
* Every returned time is tz-aware UTC (`utcoffset() == timedelta(0)`).

## Verify
```bash
uv run --frozen pytest tests/test_gpx_reader.py -q
uv run --frozen ruff check src/gpxflyover/io tests/test_gpx_reader.py
```

## Pitfalls
gpxpy returns its own `SimpleTZ`, so always convert with `astimezone(timezone.utc)`. Namespace prefixes differ
between exporters, so match local names only. Never print point coordinates of the demo file in logs.
