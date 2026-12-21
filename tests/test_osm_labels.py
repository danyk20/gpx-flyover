"""Tests for enrich/osm_labels.py (WP-12). Unit tests never touch the network."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import FIXTURES_DIR, make_track

import gpxflyover.enrich.osm_labels as osm_labels
from gpxflyover.enrich.osm_labels import (
    build_overpass_query,
    fetch_osm_labels,
    parse_overpass_json,
    select_labels,
)
from gpxflyover.models import PlaceLabel

SAMPLE_PATH = FIXTURES_DIR / "overpass_sample.json"
BBOX = (47.300000, 8.400000, 47.400000, 8.500000)
ALL_KINDS = ["peak", "saddle", "city", "town", "village", "hamlet", "water"]


def _sample_bytes() -> bytes:
    return SAMPLE_PATH.read_bytes()


def _sample_data() -> dict[str, Any]:
    return json.loads(_sample_bytes())


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class _FakeUrlopen:
    """Stands in for urllib.request.urlopen; counts calls and records the last request."""

    def __init__(self, body: bytes | None = None, error: BaseException | None = None) -> None:
        self.body = body
        self.error = error
        self.calls = 0
        self.request: urllib.request.Request | None = None
        self.timeout: float | None = None
        self.context: ssl.SSLContext | None = None

    def __call__(
        self,
        request: urllib.request.Request,
        timeout: float | None = None,
        context: ssl.SSLContext | None = None,
        **_: Any,
    ) -> _FakeResponse:
        self.calls += 1
        self.request = request
        self.timeout = timeout
        self.context = context
        if self.error is not None:
            raise self.error
        assert self.body is not None
        return _FakeResponse(self.body)


class _ScriptedUrlopen:
    """Raises each queued outcome in turn (an exception instance), then returns `body`."""

    def __init__(self, outcomes: list[BaseException], body: bytes) -> None:
        self.outcomes = list(outcomes)
        self.body = body
        self.calls = 0

    def __call__(self, request: urllib.request.Request, timeout: float | None = None, **_: Any) -> _FakeResponse:
        self.calls += 1
        if self.outcomes:
            raise self.outcomes.pop(0)
        return _FakeResponse(self.body)


def _http_error(code: int, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://overpass.example.invalid/api/interpreter", code, "err", headers or {}, None)


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Record retry waits instead of sleeping; every test in this module runs without real delays."""
    waits: list[float] = []
    monkeypatch.setattr(osm_labels.time, "sleep", waits.append)
    return waits


def _label(name: str, kind: str, lat: float, lon: float, priority: float) -> PlaceLabel:
    return PlaceLabel(name=name, kind=kind, lat=lat, lon=lon, ele_m=None, priority=priority)


# ---------------------------------------------------------------- query


def test_query_contains_bbox_in_overpass_order_and_all_requested_kinds() -> None:
    query = build_overpass_query(BBOX, ALL_KINDS)
    assert "(47.300000,8.400000,47.400000,8.500000)" in query
    assert query.startswith("[out:json][timeout:50];")
    assert query.rstrip().endswith("out center tags;")
    assert 'node["natural"="peak"]["name"]' in query
    assert 'node["natural"="saddle"]["name"]' in query
    assert 'node["place"~"^(city|town|village|hamlet)$"]["name"]' in query
    assert 'way["natural"="water"]["name"]' in query
    assert 'relation["natural"="water"]["name"]' in query


def test_query_includes_only_requested_kinds() -> None:
    query = build_overpass_query(BBOX, ["peak", "city"])
    assert 'node["natural"="peak"]' in query
    assert 'node["place"~"^(city)$"]' in query
    assert "saddle" not in query
    assert "water" not in query
    assert "town" not in query
    assert "village" not in query


def test_query_without_place_kinds_has_no_place_line() -> None:
    query = build_overpass_query(BBOX, ["peak", "water"])
    assert '"place"' not in query
    assert 'way["natural"="water"]' in query


def test_query_rejects_unsupported_only_kinds_and_bad_bbox() -> None:
    with pytest.raises(ValueError):
        build_overpass_query(BBOX, ["motorway"])
    with pytest.raises(ValueError):
        build_overpass_query((47.4, 8.4, 47.3, 8.5), ["peak"])  # min_lat > max_lat
    with pytest.raises(ValueError):
        build_overpass_query((47.3, 8.4, 47.4), ["peak"])  # type: ignore[arg-type]


# ---------------------------------------------------------------- parsing


def test_parse_sample_gives_six_labels_with_kinds_elevations_and_priorities() -> None:
    labels = {label.name: label for label in parse_overpass_json(_sample_data())}
    assert len(labels) == 6  # unnamed peak skipped

    uetli = labels["Uetliberg"]
    assert uetli.kind == "peak"
    assert uetli.ele_m == 869.0
    assert uetli.priority == pytest.approx(3.869 + 0.5)
    assert uetli.lat == pytest.approx(47.3513)
    assert uetli.lon == pytest.approx(8.4918)

    hohe = labels["Hohe Egg"]
    assert hohe.kind == "peak"
    assert hohe.ele_m is None
    assert hohe.priority == pytest.approx(3.0)

    assert labels["Adliswil"].kind == "town"
    assert labels["Adliswil"].priority == pytest.approx(4.0 + 0.5)  # wikipedia bonus
    assert labels["Waldegg"].kind == "village"
    assert labels["Waldegg"].priority == pytest.approx(2.5)

    lake = labels["Katzensee"]
    assert lake.kind == "water"
    assert lake.lat == pytest.approx(47.3900)  # taken from 'center'
    assert lake.lon == pytest.approx(8.4700)
    assert lake.priority == pytest.approx(3.0)

    saddle = labels["Sattel"]
    assert saddle.kind == "saddle"
    assert saddle.priority == pytest.approx(1.5)


@pytest.mark.parametrize(
    ("ele_tag", "expected"),
    [("869", 869.0), ("869 m", 869.0), ("869;870", 869.0), ("  1200.5", 1200.5), ("high", None), ("", None)],
)
def test_ele_tag_leading_number(ele_tag: str, expected: float | None) -> None:
    data = {
        "elements": [
            {"type": "node", "lat": 47.0, "lon": 8.0, "tags": {"natural": "peak", "name": "X", "ele": ele_tag}}
        ]
    }
    (label,) = parse_overpass_json(data)
    assert label.ele_m == expected


def test_parse_skips_unnamed_unsupported_and_positionless_elements() -> None:
    data = {
        "elements": [
            {"type": "node", "lat": 47.0, "lon": 8.0, "tags": {"natural": "peak"}},  # no name
            {"type": "node", "lat": 47.0, "lon": 8.0, "tags": {"name": "Shop", "shop": "bakery"}},  # other kind
            {"type": "relation", "tags": {"natural": "water", "name": "Nowhere"}},  # no position
            {"type": "way", "center": {"lat": 47.1, "lon": 8.1}, "tags": {"natural": "peak", "name": "Way peak"}},
        ]
    }
    labels = parse_overpass_json(data)
    assert [(lb.name, lb.kind) for lb in labels] == [("Way peak", "peak")]


def test_parse_empty_response() -> None:
    assert parse_overpass_json({}) == []
    assert parse_overpass_json({"elements": []}) == []


# ---------------------------------------------------------------- fetch and cache


def test_fetch_caches_first_response_and_second_call_is_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = _FakeUrlopen(body=_sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    url = "https://overpass.example.invalid/api/interpreter"

    first = fetch_osm_labels(BBOX, ["peak", "town"], url, tmp_path, timeout_s=12.0)
    assert len(first) == 6
    assert fake.calls == 1
    assert fake.timeout == 12.0
    assert fake.request is not None
    assert fake.request.get_method() == "POST"
    assert fake.request.get_header("User-agent") == "gpxflyover/0.1.0"
    assert b"data=" in (fake.request.data or b"")
    cache_files = list((tmp_path / "osm").glob("*.json"))
    assert len(cache_files) == 1

    second = fetch_osm_labels(BBOX, ["peak", "town"], url, tmp_path)
    assert fake.calls == 1  # served from cache, no network call
    assert [(lb.name, lb.kind) for lb in second] == [(lb.name, lb.kind) for lb in first]


def test_cache_is_keyed_by_query(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeUrlopen(body=_sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    url = "https://overpass.example.invalid/api/interpreter"
    fetch_osm_labels(BBOX, ["peak"], url, tmp_path)
    fetch_osm_labels(BBOX, ["water"], url, tmp_path)
    assert fake.calls == 2
    assert len(list((tmp_path / "osm").glob("*.json"))) == 2


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("unreachable"),
        urllib.error.HTTPError("https://x.invalid", 504, "Gateway Timeout", {}, None),
        TimeoutError("timed out"),
    ],
)
def test_network_errors_return_empty_and_write_no_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _FakeUrlopen(error=error))
    labels = fetch_osm_labels(BBOX, ["peak"], "https://overpass.example.invalid/api/interpreter", tmp_path)
    assert labels == []
    assert list(tmp_path.rglob("*.json")) == []


def test_invalid_json_returns_empty_and_writes_no_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _FakeUrlopen(body=b"<html>rate limited</html>"))
    labels = fetch_osm_labels(BBOX, ["peak"], "https://overpass.example.invalid/api/interpreter", tmp_path)
    assert labels == []
    assert list(tmp_path.rglob("*.json")) == []


# ---------------------------------------------------------------- select_labels


def test_select_drops_labels_beyond_max_distance() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    near = _label("Near", "peak", 47.375, 8.452, 3.0)
    far = _label("Far", "peak", 47.37 - 5000.0 / 111_195.0, 8.45, 9.0)  # about 5 km south of the start
    kept = select_labels([near, far], track.lat, track.lon, max_labels=10, max_distance_m=2500.0)
    assert [lb.name for lb in kept] == ["Near"]


def test_select_collapses_duplicates_keeping_higher_priority() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    low = _label("Dup", "village", 47.375, 8.452, 2.5)
    high = _label("Dup", "village", 47.3755, 8.4525, 3.5)
    kept = select_labels([low, high], track.lat, track.lon, max_labels=10, max_distance_m=2500.0, min_separation_m=0)
    assert len(kept) == 1
    assert kept[0].priority == pytest.approx(3.5)


def test_select_same_name_different_kind_is_not_a_duplicate() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    peak = _label("Rigi", "peak", 47.375, 8.452, 3.0)
    town = _label("Rigi", "town", 47.3755, 8.4525, 4.0)
    kept = select_labels([peak, town], track.lat, track.lon, max_labels=10, max_distance_m=2500.0, min_separation_m=0)
    assert len(kept) == 2


def test_select_declutters_labels_closer_than_min_separation() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    dlat_100m = 100.0 / 111_195.0
    strong = _label("Strong", "city", 47.375, 8.452, 5.0)
    weak = _label("Weak", "peak", 47.375 + dlat_100m, 8.452, 3.0)
    kept = select_labels([weak, strong], track.lat, track.lon, max_labels=10, max_distance_m=2500.0)
    assert [lb.name for lb in kept] == ["Strong"]


def test_select_respects_max_labels_and_priority_order() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    step = 0.009  # about 1 km between labels, well above min_separation_m
    labels = [_label(f"P{k}", "peak", 47.37 + k * step, 8.45, 3.0 + k) for k in range(5)]
    kept = select_labels(labels, track.lat, track.lon, max_labels=3, max_distance_m=2500.0)
    assert [lb.name for lb in kept] == ["P4", "P3", "P2"]
    assert select_labels(labels, track.lat, track.lon, max_labels=0, max_distance_m=2500.0) == []


def test_select_is_deterministic_for_equal_priorities() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    labels = [
        _label("Beta", "peak", 47.375, 8.452, 3.0),
        _label("Alpha", "water", 47.3801, 8.4501, 3.0),
    ]
    kept = select_labels(labels, track.lat, track.lon, max_labels=10, max_distance_m=2500.0, min_separation_m=0)
    assert [lb.name for lb in kept] == ["Alpha", "Beta"]


def test_select_handles_empty_inputs() -> None:
    track = make_track(lat0=47.37, lon0=8.45)
    assert select_labels([], track.lat, track.lon, max_labels=5, max_distance_m=2500.0) == []
    with pytest.raises(ValueError):
        select_labels([], np.array([]), np.array([]), max_labels=5, max_distance_m=2500.0)


def test_select_decimates_long_tracks() -> None:
    track = make_track(n=50_000, dt=1.0, speed=3.0, lat0=47.37, lon0=8.45)
    label = _label("Mid", "peak", float(track.lat[25_000]) + 0.0005, float(track.lon[25_000]), 3.0)
    kept = select_labels([label], track.lat, track.lon, max_labels=5, max_distance_m=2500.0)
    assert [lb.name for lb in kept] == ["Mid"]


# ---------------------------------------------------------------- network (manual)


@pytest.mark.network
def test_live_overpass_query_returns_labels(tmp_path: Path) -> None:
    labels = fetch_osm_labels(
        (47.34, 8.47, 47.36, 8.50),
        ["peak", "saddle", "city", "town", "village", "water"],
        "https://overpass-api.de/api/interpreter",
        tmp_path,
        timeout_s=60.0,
    )
    assert len(labels) >= 1


def test_fetch_verifies_tls_with_the_os_trust_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import truststore

    fake = _FakeUrlopen(body=b'{"elements": []}')
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    fetch_osm_labels((47.34, 8.47, 47.36, 8.50), ["peak"], "https://overpass.example/api/interpreter", tmp_path)
    assert isinstance(fake.context, truststore.SSLContext)
    assert fake.context.verify_mode == ssl.CERT_REQUIRED


def test_connection_reset_while_reading_returns_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(urllib.request, "urlopen", _FakeUrlopen(error=ConnectionResetError("reset by peer")))
    labels = fetch_osm_labels(
        (47.34, 8.47, 47.36, 8.50), ["peak"], "https://overpass.example/api/interpreter", tmp_path
    )
    assert labels == []
    assert not (tmp_path / "osm").exists() or not any((tmp_path / "osm").iterdir())


# ---------------------------------------------------------------- retries


_URL = "https://overpass.example.invalid/api/interpreter"


def test_retries_once_after_502_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]
) -> None:
    fake = _ScriptedUrlopen([_http_error(502)], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    labels = fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)
    assert len(labels) == 6
    assert fake.calls == 2
    assert _no_real_sleep == [5.0]
    assert len(list((tmp_path / "osm").glob("*.json"))) == 1  # cache written after success


def test_gives_up_after_three_504s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    fake = _ScriptedUrlopen([_http_error(504), _http_error(504), _http_error(504)], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    with caplog.at_level("INFO", logger="gpxflyover.enrich.osm_labels"):
        labels = fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)
    assert labels == []
    assert fake.calls == 3
    assert _no_real_sleep == [5.0, 15.0]
    assert list(tmp_path.rglob("*.json")) == []  # failed request writes no cache
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    infos = [r for r in caplog.records if r.levelname == "INFO"]
    assert len(warnings) == 1
    assert len(infos) == 2


def test_404_is_not_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]) -> None:
    fake = _ScriptedUrlopen([_http_error(404)], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path) == []
    assert fake.calls == 1
    assert _no_real_sleep == []


def test_retry_after_header_is_honoured_on_429(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]
) -> None:
    fake = _ScriptedUrlopen([_http_error(429, {"Retry-After": "7"})], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert len(fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)) == 6
    assert fake.calls == 2
    assert _no_real_sleep == [7.0]


def test_retry_after_is_capped_and_ignored_when_not_numeric(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]
) -> None:
    fake = _ScriptedUrlopen(
        [_http_error(503, {"Retry-After": "600"}), _http_error(503, {"Retry-After": "soon"})], _sample_bytes()
    )
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert len(fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)) == 6
    assert _no_real_sleep == [60.0, 15.0]


def test_retry_after_is_not_used_for_502(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]
) -> None:
    fake = _ScriptedUrlopen([_http_error(502, {"Retry-After": "7"})], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)
    assert _no_real_sleep == [5.0]


def test_timeout_is_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]) -> None:
    fake = _ScriptedUrlopen([TimeoutError("timed out")], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert len(fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)) == 6
    assert fake.calls == 2
    assert _no_real_sleep == [5.0]


def test_url_error_with_timeout_reason_is_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]
) -> None:
    fake = _ScriptedUrlopen([urllib.error.URLError(TimeoutError("slow"))], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert len(fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path)) == 6
    assert _no_real_sleep == [5.0]


def test_url_error_without_timeout_is_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_real_sleep: list[float]
) -> None:
    fake = _ScriptedUrlopen([urllib.error.URLError("name resolution failed")], _sample_bytes())
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert fetch_osm_labels(BBOX, ["peak"], _URL, tmp_path) == []
    assert fake.calls == 1
    assert _no_real_sleep == []
