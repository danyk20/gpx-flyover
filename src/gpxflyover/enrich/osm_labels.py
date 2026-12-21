"""OpenStreetMap place labels (peaks, saddles, settlements, lakes) from the Overpass API.

Units: coordinates in WGS84 degrees, elevations in metres above mean sea level, distances in metres.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import truststore

from gpxflyover import __version__
from gpxflyover.geo import haversine_m
from gpxflyover.models import PlaceLabel

logger = logging.getLogger(__name__)

_PLACE_KINDS: tuple[str, ...] = ("city", "town", "village", "hamlet")
_SUPPORTED_KINDS: frozenset[str] = frozenset({"peak", "saddle", "water", *_PLACE_KINDS})
_BASE_PRIORITY: dict[str, float] = {
    "saddle": 1.5,
    "city": 5.0,
    "town": 4.0,
    "village": 2.5,
    "hamlet": 1.0,
    "water": 3.0,
}
_WIKI_BONUS = 0.5
_MAX_TRACK_POINTS = 2000
_RETRY_DELAYS_S: tuple[float, ...] = (5.0, 15.0)  # waits before attempts 2 and 3
_RETRY_STATUS: frozenset[int] = frozenset({429, 502, 503, 504})
_RETRY_AFTER_STATUS: frozenset[int] = frozenset({429, 503})  # statuses whose Retry-After header is honoured
_RETRY_AFTER_CAP_S = 60.0
_PAIR_BUDGET = 2_000_000  # label x track-point pairs per distance chunk
_LEADING_NUMBER = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)")


def _requested_kinds(kinds: list[str]) -> set[str]:
    return {k for k in kinds if k in _SUPPORTED_KINDS}


def build_overpass_query(bbox: tuple[float, float, float, float], kinds: list[str], timeout_s: int = 50) -> str:
    """Overpass QL for named peaks/saddles/places/water inside bbox (min_lat, min_lon, max_lat, max_lon).

    Only the requested kinds are queried. Raises ValueError for a malformed bbox.
    """
    if len(bbox) != 4:
        raise ValueError(f"bbox must have four values (min_lat, min_lon, max_lat, max_lon), got {bbox!r}")
    min_lat, min_lon, max_lat, max_lon = (float(v) for v in bbox)
    if min_lat > max_lat or min_lon > max_lon:
        raise ValueError(f"bbox minimum exceeds maximum: {bbox!r}")
    area = f"({min_lat:.6f},{min_lon:.6f},{max_lat:.6f},{max_lon:.6f})"
    wanted = _requested_kinds(kinds)
    lines: list[str] = []
    if "peak" in wanted:
        lines.append(f'  node["natural"="peak"]["name"]{area};')
    if "saddle" in wanted:
        lines.append(f'  node["natural"="saddle"]["name"]{area};')
    places = [p for p in _PLACE_KINDS if p in wanted]
    if places:
        lines.append(f'  node["place"~"^({"|".join(places)})$"]["name"]{area};')
    if "water" in wanted:
        lines.append(f'  way["natural"="water"]["name"]{area};')
        lines.append(f'  relation["natural"="water"]["name"]{area};')
    if not lines:
        raise ValueError(f"no supported label kinds requested: {kinds!r}")
    body = "\n".join(lines)
    return f"[out:json][timeout:{int(timeout_s)}];\n(\n{body}\n);\nout center tags;\n"


def _leading_number(value: Any) -> float | None:
    """Leading number of an OSM 'ele' value: '869' -> 869, '869 m' -> 869, '869;870' -> 869."""
    if not isinstance(value, str):
        return None
    match = _LEADING_NUMBER.match(value)
    return float(match.group(1)) if match else None


def _kind_of(tags: dict[str, Any]) -> str | None:
    natural = tags.get("natural")
    if natural == "peak":
        return "peak"
    if natural == "saddle":
        return "saddle"
    if natural == "water":
        return "water"
    place = tags.get("place")
    if place in _PLACE_KINDS:
        return str(place)
    return None


def _priority(kind: str, ele_m: float | None, tags: dict[str, Any]) -> float:
    value = 3.0 + (ele_m or 0.0) / 1000.0 if kind == "peak" else _BASE_PRIORITY[kind]
    if "wikidata" in tags or "wikipedia" in tags:
        value += _WIKI_BONUS
    return value


def parse_overpass_json(data: dict[str, Any]) -> list[PlaceLabel]:
    """Convert an Overpass JSON response (nodes, ways/relations with 'center') to PlaceLabels.

    Elements without a name, without a position or of an unsupported kind are skipped.
    """
    labels: list[PlaceLabel] = []
    for element in data.get("elements", []):
        tags = element.get("tags") or {}
        name = tags.get("name")
        if not name:
            continue
        kind = _kind_of(tags)
        if kind is None:
            continue
        if "lat" in element and "lon" in element:
            lat, lon = element["lat"], element["lon"]
        elif "center" in element:
            lat, lon = element["center"].get("lat"), element["center"].get("lon")
        else:
            continue
        if lat is None or lon is None:
            continue
        ele_m = _leading_number(tags.get("ele"))
        labels.append(
            PlaceLabel(
                name=str(name),
                kind=kind,
                lat=float(lat),
                lon=float(lon),
                ele_m=ele_m,
                priority=_priority(kind, ele_m, tags),
            )
        )
    return labels


def _cache_path(cache_dir: Path, overpass_url: str, query: str) -> Path:
    digest = hashlib.sha1((overpass_url + query).encode("utf-8"), usedforsecurity=False).hexdigest()
    return cache_dir / "osm" / f"{digest[:16]}.json"


def _write_cache_atomic(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def _ssl_context() -> ssl.SSLContext:
    """TLS context that verifies servers against the operating system's trust store.

    python.org builds of Python on macOS ship without CA certificates until "Install Certificates" is run, so the
    default context rejects every server there; the OS store also holds any company root certificates.
    """
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _post_with_retries(request: urllib.request.Request, timeout_s: float) -> bytes | None:
    """POST with up to len(_RETRY_DELAYS_S) + 1 attempts; None after giving up (logged once as a warning).

    Retried: HTTP 429/502/503/504 and timeouts. Any other error gives up at once.
    """
    max_attempts = len(_RETRY_DELAYS_S) + 1
    for attempt in range(max_attempts):
        try:
            with urllib.request.urlopen(request, timeout=timeout_s, context=_ssl_context()) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            retry_after = _retry_after_s(exc)
            status = exc.code
            retryable = status in _RETRY_STATUS
            failure: str = f"HTTP {status}"
            exc.close()
        except (OSError, http.client.HTTPException) as exc:  # URLError and TimeoutError are OSErrors
            retry_after = None
            retryable = _is_timeout(exc)
            failure = f"{type(exc).__name__}: {exc}"
        if not retryable or attempt == max_attempts - 1:
            logger.warning("Overpass request failed (%s); continuing without OSM labels", failure)
            return None
        wait_s = retry_after if retry_after is not None else _RETRY_DELAYS_S[attempt]
        logger.info(
            "Overpass request failed (%s); retry %d of %d in %.0f s",
            failure,
            attempt + 1,
            max_attempts - 1,
            wait_s,
        )
        time.sleep(wait_s)
    return None  # not reached: the loop always returns


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    return isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError)


def _retry_after_s(exc: urllib.error.HTTPError) -> float | None:
    """Numeric Retry-After of a 429/503 response in s, capped at _RETRY_AFTER_CAP_S; None if absent or not numeric."""
    if exc.code not in _RETRY_AFTER_STATUS or exc.headers is None:
        return None
    value = exc.headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    if seconds < 0:
        return None
    return min(seconds, _RETRY_AFTER_CAP_S)


def fetch_osm_labels(
    bbox: tuple[float, float, float, float],
    kinds: list[str],
    overpass_url: str,
    cache_dir: Path,
    timeout_s: float = 60.0,
) -> list[PlaceLabel]:
    """Query Overpass (POST) with an on-disk JSON cache keyed by the query; [] plus a warning on network errors."""
    if not _requested_kinds(kinds):
        logger.warning("no supported OSM label kinds requested: %s", kinds)
        return []
    query = build_overpass_query(bbox, kinds)
    path = _cache_path(Path(cache_dir), overpass_url, query)
    if path.is_file():
        try:
            cached = json.loads(path.read_bytes())
            return parse_overpass_json(cached)
        except (OSError, ValueError):
            logger.warning("ignoring unreadable OSM cache %s", path)

    body = urllib.parse.urlencode({"data": query}).encode("ascii")
    request = urllib.request.Request(
        overpass_url,
        data=body,
        headers={"User-Agent": f"gpxflyover/{__version__}"},
        method="POST",
    )
    raw = _post_with_retries(request, timeout_s)
    if raw is None:
        return []

    try:
        data = json.loads(raw)
    except ValueError as exc:
        logger.warning("Overpass returned invalid JSON (%s); continuing without OSM labels", exc)
        return []
    if not isinstance(data, dict):
        logger.warning("Overpass returned an unexpected payload; continuing without OSM labels")
        return []

    try:
        _write_cache_atomic(path, raw)
    except OSError as exc:
        logger.warning("could not write OSM cache %s: %s", path, exc)
    return parse_overpass_json(data)


def _nearest_track_distance_m(
    lat: np.ndarray, lon: np.ndarray, track_lat: np.ndarray, track_lon: np.ndarray
) -> np.ndarray:
    """Distance in m from each (lat, lon) to the nearest track point; the track is decimated to <= 2000 points."""
    n = track_lat.shape[0]
    if n > _MAX_TRACK_POINTS:
        idx = np.unique(np.linspace(0, n - 1, _MAX_TRACK_POINTS).round().astype(np.int64))
        track_lat = track_lat[idx]
        track_lon = track_lon[idx]
    chunk = max(1, _PAIR_BUDGET // track_lat.shape[0])
    out = np.empty(lat.shape[0], dtype=np.float64)
    for start in range(0, lat.shape[0], chunk):
        sl = slice(start, start + chunk)
        d = haversine_m(lat[sl, None], lon[sl, None], track_lat[None, :], track_lon[None, :])
        out[sl] = d.min(axis=1)
    return out


def select_labels(
    labels: list[PlaceLabel],
    track_lat: np.ndarray,
    track_lon: np.ndarray,
    max_labels: int,
    max_distance_m: float,
    min_separation_m: float = 400.0,
) -> list[PlaceLabel]:
    """Labels near the track, de-duplicated, decluttered, highest priority first, at most max_labels."""
    if max_labels < 0:
        raise ValueError(f"max_labels must be >= 0, got {max_labels}")
    if max_distance_m < 0 or min_separation_m < 0:
        raise ValueError("max_distance_m and min_separation_m must be >= 0")
    track_lat = np.asarray(track_lat, dtype=np.float64)
    track_lon = np.asarray(track_lon, dtype=np.float64)
    if track_lat.shape != track_lon.shape or track_lat.ndim != 1 or track_lat.size == 0:
        raise ValueError("track_lat and track_lon must be non-empty 1-D arrays of equal length")
    if max_labels == 0 or not labels:
        return []

    lat = np.array([label.lat for label in labels], dtype=np.float64)
    lon = np.array([label.lon for label in labels], dtype=np.float64)
    near = _nearest_track_distance_m(lat, lon, track_lat, track_lon) <= max_distance_m
    candidates = [label for label, keep in zip(labels, near, strict=True) if keep]

    best: dict[tuple[str, str], PlaceLabel] = {}
    for label in candidates:
        key = (label.name, label.kind)
        current = best.get(key)
        if current is None or label.priority > current.priority:
            best[key] = label

    ordered = sorted(best.values(), key=lambda lb: (-lb.priority, lb.name, lb.kind, lb.lat, lb.lon))

    selected: list[PlaceLabel] = []
    sel_lat: list[float] = []
    sel_lon: list[float] = []
    for label in ordered:
        if len(selected) >= max_labels:
            break
        if sel_lat:
            too_close = haversine_m(label.lat, label.lon, np.array(sel_lat), np.array(sel_lon)) < min_separation_m
            if np.any(too_close):
                continue
        selected.append(label)
        sel_lat.append(label.lat)
        sel_lon.append(label.lon)
    return selected
