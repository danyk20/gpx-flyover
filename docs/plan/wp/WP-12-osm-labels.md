# WP-12 — OSM peak and place labels

**Wave 2 · needs WP-03 · drawn by WP-17**

## Goal
Fetch named peaks, saddles, settlements and lakes around the track from OpenStreetMap (Overpass API), cache them,
and pick a readable subset for 3D labels.

## Files you own
`src/gpxflyover/enrich/osm_labels.py`, `tests/test_osm_labels.py`, `tests/fixtures/overpass_sample.json`

## `build_overpass_query(bbox, kinds, timeout_s=50)`
bbox = `(min_lat, min_lon, max_lat, max_lon)` → Overpass order `(south, west, north, east)` with 6 decimals.
Include only the requested kinds:
```
[out:json][timeout:50];
(
  node["natural"="peak"]["name"](S,W,N,E);                       ← "peak"
  node["natural"="saddle"]["name"](S,W,N,E);                     ← "saddle"
  node["place"~"^(city|town|village)$"]["name"](S,W,N,E);        ← kinds ∩ {city, town, village, hamlet}
  way["natural"="water"]["name"](S,W,N,E);                       ← "water"
  relation["natural"="water"]["name"](S,W,N,E);                  ← "water"
);
out center tags;
```

## `parse_overpass_json(data)`
For each element of `data.get("elements", [])`: skip without `tags.name`; position from `lat`/`lon` (nodes) or
`center.lat`/`center.lon` (ways, relations; skip if absent). Kind: `natural=peak` → "peak", `natural=saddle` →
"saddle", `place` ∈ {city, town, village, hamlet} → that value, `natural=water` → "water"; anything else is skipped.
`ele`: leading number of `tags["ele"]` ("869", "869 m", "869;870" → 869.0), otherwise None.
Priority: peak `3 + (ele or 0) / 1000`, saddle 1.5, city 5, town 4, village 2.5, hamlet 1, water 3; +0.5 if the tags
contain `wikidata` or `wikipedia`.

## `fetch_osm_labels(bbox, kinds, overpass_url, cache_dir, timeout_s=60.0)`
* Cache file `cache_dir / "osm" / f"{sha1(overpass_url + query)[:16]}.json"`; if present, parse it and return.
* Otherwise POST `urllib.parse.urlencode({"data": query})` with `User-Agent: gpxflyover/0.1` (generic: no personal
  data in headers or URL) and `timeout=timeout_s`; write the cache atomically (tmp + `os.replace`); parse and return.
* `URLError`, `HTTPError`, `TimeoutError` and invalid JSON → `logger.warning(...)`, return `[]`, write no cache.

## `select_labels(labels, track_lat, track_lon, max_labels, max_distance_m, min_separation_m=400.0)`
1. Distance from each label to the nearest track point: vectorised `haversine_m` against the track decimated to at
   most 2,000 points (chunk the labels if needed). Keep labels with distance ≤ `max_distance_m`.
2. De-duplicate by `(name, kind)`, keeping the higher priority.
3. Sort by priority (descending), then name (stable output); greedily skip labels closer than `min_separation_m` to
   an already selected one; stop at `max_labels`.

## Tests (`tests/test_osm_labels.py`)
* Create `tests/fixtures/overpass_sample.json` by hand: a peak with `ele "869"` and `wikidata`, a peak without ele,
  a village, a town, a water way with `center`, a saddle, and one node without a name.
* Parsing gives 6 labels with the right kinds, elevations and priorities (peak with wikidata = 3.869 + 0.5).
* The query contains `47.300000,8.400000,47.400000,8.500000` for that bbox, and only the requested kinds.
* Cache: monkeypatch `urllib.request.urlopen` with a fake that returns the sample bytes and counts calls; the first
  fetch writes the cache, the second performs no call. A fake raising `URLError` → `[]` and no cache file.
* `select_labels` with `make_track(lat0=47.37, lon0=8.45)`: a label 5 km away is dropped at `max_distance_m=2500`;
  duplicates collapse; two labels 100 m apart → only the higher priority one stays; `max_labels` respected.
* `@pytest.mark.network`: a real query for bbox (47.34, 8.47, 47.36, 8.50) returns at least one label.

## Verify
```bash
uv run --frozen pytest tests/test_osm_labels.py -q
uv run --frozen ruff check src/gpxflyover/enrich/osm_labels.py tests/test_osm_labels.py
```
