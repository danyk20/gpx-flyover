"""Write the synthetic GPX fixtures used by the test suite (stdlib only).

Run once with: uv run --frozen python tests/fixtures/make_fixtures.py
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
START = datetime(2026, 6, 1, 8, 0, 0, tzinfo=UTC)
M_PER_DEG = 111_195.0  # metres per degree of latitude (spec value)

GPX_OPEN = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<gpx version="1.1" creator="fixtures" xmlns="http://www.topografix.com/GPX/1/1" '
    'xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">\n'
)
GPX_CLOSE = "</gpx>\n"


def _time(t: datetime, naive: bool = False) -> str:
    text = t.strftime("%Y-%m-%dT%H:%M:%S")
    return text if naive else text + "Z"


def _pt(
    lat: float, lon: float, ele: float | None = None, when: datetime | None = None, ext: str = "", naive: bool = False
) -> str:
    parts = []
    if ele is not None:
        parts.append(f"<ele>{ele:.2f}</ele>")
    if when is not None:
        parts.append(f"<time>{_time(when, naive)}</time>")
    parts.append(ext)
    inner = "".join(parts)
    return f'<trkpt lat="{lat:.7f}" lon="{lon:.7f}">{inner}</trkpt>\n'


def _trk(
    points: list[str], segments: list[list[str]] | None = None, name: str | None = None, kind: str | None = None
) -> str:
    head = "<trk>"
    if name:
        head += f"<name>{name}</name>"
    if kind:
        head += f"<type>{kind}</type>"
    if segments is None:
        segments = [points]
    body = "".join(f"<trkseg>\n{''.join(seg)}</trkseg>\n" for seg in segments)
    return head + "\n" + body + "</trk>\n"


def _write(name: str, text: str) -> None:
    (HERE / name).write_text(GPX_OPEN + text + GPX_CLOSE, encoding="utf-8")


def straight_line() -> None:
    """101 points due north from (46.0, 7.0), 1 s apart, 10 m per step, ele 1000."""
    step = 10.0 / M_PER_DEG
    pts = [_pt(46.0 + i * step, 7.0, 1000.0, START + timedelta(seconds=i)) for i in range(101)]
    _write("straight_line.gpx", _trk(pts, name="Straight line"))


def climb_loop() -> None:
    """361 points on a 500 m radius circle around (46.5, 8.0), 2 s apart, ele = 1000 + 100 sin(theta)."""
    lat0, lon0, radius = 46.5, 8.0, 500.0
    pts = []
    for i in range(361):
        theta = math.radians(i)
        lat = lat0 + radius * math.cos(theta) / M_PER_DEG
        lon = lon0 + radius * math.sin(theta) / (M_PER_DEG * math.cos(math.radians(lat0)))
        ele = 1000.0 + 100.0 * math.sin(theta)
        pts.append(_pt(lat, lon, ele, START + timedelta(seconds=2 * i)))
    _write("climb_loop.gpx", _trk(pts, name="Climb loop"))


def with_pause() -> None:
    """301 moving points (3 m/s), 120 standing points (+-0.5 m smooth jitter), 300 moving points, 1 s apart."""
    lat0, lon0 = 46.0, 7.0
    step = 3.0 / M_PER_DEG
    pts = []
    t = 0
    for i in range(301):  # moving
        pts.append(_pt(lat0 + i * step, lon0, 1000.0, START + timedelta(seconds=t)))
        t += 1
    base_lat = lat0 + 300 * step
    for k in range(1, 121):  # standing, smooth deterministic jitter, amplitude 0.5 m
        jitter_m = 0.5 * math.sin(2 * math.pi * k / 60.0)
        pts.append(_pt(base_lat + jitter_m / M_PER_DEG, lon0, 1000.0, START + timedelta(seconds=t)))
        t += 1
    end_lat = base_lat
    for j in range(1, 301):  # moving again
        pts.append(_pt(end_lat + j * step, lon0, 1000.0, START + timedelta(seconds=t)))
        t += 1
    _write("with_pause.gpx", _trk(pts, name="With pause"))


def garmin_ext() -> None:
    """60 points, 1 s apart; Garmin TrackPointExtension hr 120..179 and cad 80; plain power 200..259."""
    step = 3.0 / M_PER_DEG
    pts = []
    for i in range(60):
        ext = (
            "<extensions>"
            "<gpxtpx:TrackPointExtension>"
            f"<gpxtpx:hr>{120 + i}</gpxtpx:hr>"
            "<gpxtpx:cad>80</gpxtpx:cad>"
            "</gpxtpx:TrackPointExtension>"
            f"<power>{200 + i}</power>"
            "</extensions>"
        )
        pts.append(_pt(46.0 + i * step, 7.0, 1000.0, START + timedelta(seconds=i), ext=ext))
    _write("garmin_ext.gpx", _trk(pts, name="Ext Test", kind="running"))


def multi_segment() -> None:
    """Two track segments of 50 points each, separated by a 300 s time gap."""
    step = 3.0 / M_PER_DEG
    seg_a, seg_b = [], []
    for i in range(50):
        seg_a.append(_pt(46.0 + i * step, 7.0, 1000.0, START + timedelta(seconds=i)))
    gap_start = START + timedelta(seconds=49 + 300)
    for i in range(50):
        seg_b.append(_pt(46.0 + (50 + i) * step, 7.0, 1000.0, gap_start + timedelta(seconds=i)))
    _write("multi_segment.gpx", _trk([], segments=[seg_a, seg_b], name="Multi segment"))


def no_time() -> None:
    """50 points without <time>."""
    step = 3.0 / M_PER_DEG
    pts = [_pt(46.0 + i * step, 7.0, 1000.0) for i in range(50)]
    _write("no_time.gpx", _trk(pts, name="No time"))


def no_ele() -> None:
    """50 points with times and no <ele>."""
    step = 3.0 / M_PER_DEG
    pts = [_pt(46.0 + i * step, 7.0, None, START + timedelta(seconds=i)) for i in range(50)]
    _write("no_ele.gpx", _trk(pts, name="No ele"))


def spike() -> None:
    """straight_line with point 50 moved 5 km east (outlier for cleaning tests)."""
    step = 10.0 / M_PER_DEG
    pts = []
    for i in range(101):
        lat = 46.0 + i * step
        lon = 7.0
        if i == 50:
            lon += 5000.0 / (M_PER_DEG * math.cos(math.radians(lat)))
        pts.append(_pt(lat, lon, 1000.0, START + timedelta(seconds=i)))
    _write("spike.gpx", _trk(pts, name="Spike"))


def minimal() -> None:
    """Exactly two points 10 m apart, 5 s apart."""
    step = 10.0 / M_PER_DEG
    pts = [
        _pt(46.0, 7.0, 1000.0, START),
        _pt(46.0 + step, 7.0, 1000.0, START + timedelta(seconds=5)),
    ]
    _write("minimal.gpx", _trk(pts, name="Minimal"))


def empty() -> None:
    """Valid GPX with a track but no points."""
    _write("empty.gpx", "<trk><name>Empty</name><trkseg>\n</trkseg>\n</trk>\n")


def route_only() -> None:
    """A <rte> with 20 <rtept> and no <trk>."""
    step = 10.0 / M_PER_DEG
    pts = "".join(f'<rtept lat="{46.0 + i * step:.7f}" lon="{7.0:.7f}"><ele>1000.00</ele></rtept>\n' for i in range(20))
    _write("route_only.gpx", f"<rte><name>Route only</name>\n{pts}</rte>\n")


def naive_time() -> None:
    """10 points whose <time> lacks the Z suffix (must be read as UTC)."""
    step = 3.0 / M_PER_DEG
    pts = [_pt(46.0 + i * step, 7.0, 1000.0, START + timedelta(seconds=i), naive=True) for i in range(10)]
    _write("naive_time.gpx", _trk(pts, name="Naive time"))


def main() -> None:
    for fn in (
        straight_line,
        climb_loop,
        with_pause,
        garmin_ext,
        multi_segment,
        no_time,
        no_ele,
        spike,
        minimal,
        empty,
        route_only,
        naive_time,
    ):
        fn()
        print("wrote", fn.__name__)


if __name__ == "__main__":
    main()
