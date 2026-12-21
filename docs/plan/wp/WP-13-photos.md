# WP-13 — Geotagged photos and timezone

**Wave 2 · needs WP-03 · used by WP-08 (holds), WP-10 (cards), WP-17 (pins), WP-18**

## Goal
Read EXIF time and GPS from a folder of photos (JPEG, HEIC, PNG, TIFF), place each photo on the track, and create
the timeline holds that pause the movement while a photo is shown. Also resolve the activity's local timezone.

## Files you own
`src/gpxflyover/enrich/photos.py`, `src/gpxflyover/enrich/timezone.py`, `tests/test_photos.py`, `tests/test_timezone.py`

## `timezone.py`
* `timezone_for(lat, lon)`: a cached `TimezoneFinder(in_memory=True)` (module-level `functools.lru_cache` getter);
  `timezone_at(lng=lon, lat=lat)` → `ZoneInfo(name)`; None or error → `ZoneInfo("UTC")`.
* `resolve_timezone(setting, lat, lon)`: `"auto"` → `timezone_for`; otherwise `ZoneInfo(setting)`;
  `ZoneInfoNotFoundError` → `ValueError(f"unknown timezone {setting!r}")`.

## `photos.py`
* At import: `try: from pillow_heif import register_heif_opener; register_heif_opener() except ImportError: pass`.
* `find_photos(folder)`: not a directory → `ValueError`; files directly inside with a lower-case suffix in
  `PHOTO_SUFFIXES`, sorted by name; hidden files (`.` prefix) ignored.
* `read_photo_meta(path)`: `with Image.open(path) as im: exif = im.getexif()`.
  * Size: `im.size`, swapped when orientation (tag `0x0112`) is 5, 6, 7 or 8.
  * Time: Exif IFD `exif.get_ifd(0x8769)`: `0x9003` DateTimeOriginal (`"%Y:%m:%d %H:%M:%S"`); fallback `0x0132` in
    IFD0. Offset `0x9011` OffsetTimeOriginal (`"+01:00"` → `timedelta(hours=1)`). Unparseable → None.
  * GPS: `gps = exif.get_ifd(0x8825)`; latitude = `dms(gps[2])`, negative if `gps[1] == "S"`; longitude =
    `dms(gps[4])`, negative if `gps[3] == "W"`; `dms((d, m, s)) = float(d) + float(m) / 60 + float(s) / 3600`
    (values may be `IFDRational`). Missing or malformed → None.
* `match_photos(metas, track, tz, cfg)` — per photo:
  1. UTC time: with offset → `(taken_local − offset).replace(tzinfo=UTC)`; else with tz →
     `taken_local.replace(tzinfo=tz).astimezone(UTC)`; else assume UTC. Then add `cfg.time_offset_s`.
     `t_time = (utc − track.start_time).total_seconds()` when both exist.
  2. GPS match: `d = haversine_m(lat, lon, track.lat, track.lon)`; candidates `d <= cfg.max_distance_m`. With
     `t_time`, pick the candidate whose `track.t` is closest to `t_time` (on loops and out-and-back routes the same
     spot is passed twice); otherwise the nearest candidate. `match="gps"`, `track_time_s = track.t[idx]`.
  3. Else time match: `t_time` within `[−60, t_end + 60]` → clip to `[0, t_end]`, `idx` = nearest point,
     `match="time"`, `track_time_s = clipped t_time`.
  4. Else skip with an INFO log ("not placed: no GPS within … m and no matching time").
  Sort by `track_time_s`; if more than `cfg.max_photos`, keep `max_photos` evenly spaced ones
  (`np.linspace` over indices, rounded, unique).
* `thin_photos(photos, min_gap_track_s)`: walk in time order and drop a photo whose `track_time_s` is closer than
  `min_gap_track_s` to the previously kept one.
* `make_holds(photos, hold_s)`: `[Hold(p.track_time_s, hold_s, f"photo:{i}") for i, p in enumerate(photos)]`, `[]`
  when `hold_s <= 0`. The index refers to the list passed in, which the pipeline then uses as `HudContext.photos`.
* `load_photo_image(path, max_w, max_h)`: open → `ImageOps.exif_transpose` → RGB → `thumbnail((max_w, max_h),
  Image.LANCZOS)`.

## Tests
`tests/test_timezone.py`: `timezone_for(47.37, 8.45).key == "Europe/Zurich"`; mid-ocean (0, −30) returns a ZoneInfo
without raising; `resolve_timezone("UTC", …)`; unknown name → `ValueError`.

`tests/test_photos.py` — write JPEGs into `tmp_path` with Pillow:
```python
exif = Image.Exif()
exif[0x0112] = 6                                                   # orientation: rotated
exif[0x8769] = {0x9003: "2026:12:18 10:05:00", 0x9011: "+01:00"}   # Exif IFD
exif[0x8825] = {1: "N", 2: (47.0, 22.0, 13.2), 3: "E", 4: (8.0, 27.0, 0.0)}   # GPS IFD
Image.new("RGB", (400, 200), "red").save(path, exif=exif)
```
(If this Pillow version does not write nested IFDs from dicts, use `exif.get_ifd(…)` mutation followed by
`exif.tobytes()`; first verify that the round trip works.)
* `read_photo_meta`: time, offset, lat ≈ 47.3703 ± 1e-4, lon ≈ 8.45 ± 1e-4, size (200, 400) after orientation 6.
* No EXIF → all None, size from the image. `find_photos` filters suffixes case-insensitively and ignores dot-files.
* GPS match on `make_track(lat0=47.37, lon0=8.45)` (heading north): a photo at point 300's position → `point_index`
  300 ± 2, match "gps".
* Out-and-back route built in the test (300 points north, then the same 300 points back): a photo at the position of
  point 100 with a time near the return pass is matched to the return pass (index ≈ 500).
* Time-only photo: local 10:05 without offset in Europe/Zurich (December, UTC+1) → UTC 09:05 → correct index.
* A photo 2 km from the track without time → skipped; `cfg.time_offset_s` shifts a time match.
* `max_photos` keeps an evenly spread subset; `thin_photos` drops close neighbours; `make_holds` reasons are
  `"photo:0"`, `"photo:1"`, … and `hold_s=0` gives `[]`.
* `load_photo_image` respects `max_w`/`max_h` and orientation.

## Verify
```bash
uv run --frozen pytest tests/test_photos.py tests/test_timezone.py -q
uv run --frozen ruff check src/gpxflyover/enrich/photos.py src/gpxflyover/enrich/timezone.py tests/test_photos.py tests/test_timezone.py
```

## Pitfalls
EXIF DateTimeOriginal has no timezone; the photo camera's clock may be off by minutes (that is what
`time_offset_s` is for). Never log GPS coordinates of real photos at INFO level.
