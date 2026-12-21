#!/usr/bin/env python3
"""CesiumJS headless rendering spike (WP-01). Throw-away code; findings go to spikes/REPORT.md.

Run:
  uv run --no-project --with playwright --with python-dotenv --with pillow python spikes/cesium_spike.py --help
Parent mode runs one child process per provider x variant (hard timeout, so a hang is recorded and killed).
"""

from __future__ import annotations

import argparse
import bisect
import io
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SPIKE_DIR.parent
WEB_DIR = SPIKE_DIR / "web"
OUT = SPIKE_DIR / "out"
RUNS = OUT / "runs"
LOGS = OUT / "logs"
GPX = REPO_ROOT / "demo.gpx"

CESIUM_VERSION = "1.148.1"
SWISS_LAYER_JSON = "https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/layer.json"
SWISS_IMAGERY = "https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{z}/{x}/{y}.jpeg"

PROVIDERS = ["cesium", "swisstopo", "google3d"]
TOKEN_PROVIDERS = {"cesium", "google3d"}
VARIANTS: dict[str, dict] = {
    "A": {"headless": True, "channel": None, "args": []},
    "B": {"headless": True, "channel": "chromium", "args": ["--use-angle=metal", "--ignore-gpu-blocklist"]},
    "C": {"headless": True, "channel": "chrome", "args": ["--use-angle=metal", "--ignore-gpu-blocklist"]},
    "D": {"headless": False, "channel": None, "args": ["--use-angle=metal"]},
}
COMMON_ARGS = [
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]
# Variant used for google3d when --variant all (set to the fastest GPU variant after the swisstopo run).

N_FRAMES = 30
TRACK_STEP = 10              # every 10th GPX point
TARGET_ADVANCE_M = 20.0      # target moves 20 m per frame
LOOK_AHEAD_M = 50.0          # heading = bearing to the point 50 m ahead
SLANT_M = 600.0              # camera slant range behind the target
PITCH_DEG = -35.0
FOV_DEG = 60.0
TRACK_HEIGHT_OFFSET_M = 3.0
TRACK_WIDTH_PX = 6
MARKER_PX = 16
EARTH_R = 6378137.0
SCREENSHOT_FRAMES = (0, 15, 29)
SHADOW_TIME = "2026-12-18T09:00:00Z"
RUN_TIMEOUT_S = 180          # a run that exceeds this is killed and recorded as "hang"


# ----------------------------------------------------------------------------- helpers

def redact(text: str) -> str:
    """Remove API key query values from any text before it is stored."""
    return re.sub(r"([?&]key=)[^&\s\"']+", r"\1REDACTED", text)


def load_env() -> dict:
    """Read .env (if any) and the process environment. Never print the values."""
    env: dict = {}
    path = REPO_ROOT / ".env"
    if path.exists():
        try:
            from dotenv import dotenv_values

            env.update({k: v for k, v in dotenv_values(path).items() if v})
        except ImportError:
            pass
    for key in ("CESIUM_ION_TOKEN", "GOOGLE_MAPS_API_KEY"):
        if os.environ.get(key):
            env.setdefault(key, os.environ[key])
    return env


def read_track(path: Path) -> list[tuple[float, float, float]]:
    """(lat, lon, ele) of every TRACK_STEP-th trackpoint. ele may be NaN."""
    root = ET.parse(path).getroot()
    ns = "{http://www.topografix.com/GPX/1/1}"
    pts = []
    for tp in root.iter(f"{ns}trkpt"):
        ele_el = tp.find(f"{ns}ele")
        ele = float(ele_el.text) if ele_el is not None and ele_el.text else math.nan
        pts.append((float(tp.get("lat")), float(tp.get("lon")), ele))
    return pts[::TRACK_STEP]


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(a))


def bearing_deg(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def offset_m(lat, lon, east_m, north_m):
    """Local flat offset (valid for a few km; error < 1 mm at 600 m)."""
    dlat = math.degrees(north_m / EARTH_R)
    dlon = math.degrees(east_m / (EARTH_R * math.cos(math.radians(lat))))
    return lat + dlat, lon + dlon


def fill_missing(values: list) -> list[float]:
    """Replace None/NaN with the nearest valid neighbour (protocol §2 rule). All-missing raises."""
    valid = [i for i, v in enumerate(values) if v is not None and not math.isnan(v)]
    if not valid:
        raise ValueError("all height samples are missing")
    out = []
    for i, v in enumerate(values):
        if v is None or math.isnan(v):
            j = min(valid, key=lambda k: abs(k - i))
            out.append(values[j])
        else:
            out.append(float(v))
    return out


def five_indices(track) -> list[tuple[str, int]]:
    n = len(track)
    highest = max(range(n), key=lambda i: track[i][2] if not math.isnan(track[i][2]) else -math.inf)
    return [("start", 0), ("25%", round(0.25 * (n - 1))), ("50%", round(0.5 * (n - 1))),
            ("75%", round(0.75 * (n - 1))), ("highest", highest)]


def build_frames(track, surface, utc: str | None) -> list[dict]:
    """Camera/target per frame (Python side, degrees and metres)."""
    lats = [p[0] for p in track]
    lons = [p[1] for p in track]
    cum = [0.0]
    for i in range(1, len(track)):
        cum.append(cum[-1] + haversine_m(lats[i - 1], lons[i - 1], lats[i], lons[i]))
    total = cum[-1]

    def at(s: float):
        s = min(max(s, 0.0), total)
        j = min(max(bisect.bisect_right(cum, s) - 1, 0), len(cum) - 2)
        seg = cum[j + 1] - cum[j]
        t = 0.0 if seg <= 0 else (s - cum[j]) / seg
        lat = lats[j] + t * (lats[j + 1] - lats[j])
        lon = lons[j] + t * (lons[j + 1] - lons[j])
        h = surface[j] + t * (surface[j + 1] - surface[j])
        return lat, lon, h

    hd = SLANT_M * math.cos(math.radians(-PITCH_DEG))  # horizontal part of slant range
    vd = SLANT_M * math.sin(math.radians(-PITCH_DEG))  # vertical part
    frames = []
    for f in range(N_FRAMES):
        s = f * TARGET_ADVANCE_M
        tlat, tlon, th = at(s)
        alat, alon, _ = at(s + LOOK_AHEAD_M)
        if haversine_m(tlat, tlon, alat, alon) < 1e-3:  # end of track: look back instead
            alat, alon, _ = at(s - LOOK_AHEAD_M)
            heading = bearing_deg(alat, alon, tlat, tlon)
        else:
            heading = bearing_deg(tlat, tlon, alat, alon)
        back = math.radians(heading + 180.0)
        clat, clon = offset_m(tlat, tlon, hd * math.sin(back), hd * math.cos(back))
        frames.append({
            "index": f,
            "targetDistanceM": round(s, 3),
            "camera": {"lon": clon, "lat": clat, "h": th + vd, "heading": heading,
                       "pitch": PITCH_DEG, "roll": 0.0, "fov": FOV_DEG},
            "marker": {"lon": tlon, "lat": tlat, "h": th + TRACK_HEIGHT_OFFSET_M},
            "utc": utc,
            "progressIndex": None,
            "visiblePhotos": [],
        })
    return frames


def p95(xs: list[float]) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[max(0, math.ceil(0.95 * len(s)) - 1)]


def image_stats(jpeg: bytes) -> dict | None:
    try:
        from PIL import Image, ImageStat
    except ImportError:
        return None
    img = Image.open(io.BytesIO(jpeg)).convert("L")
    st = ImageStat.Stat(img)
    return {"mean": round(st.mean[0], 2), "std": round(st.stddev[0], 2)}


def http_status(url: str, timeout: float = 20.0) -> dict:
    """GET via curl (the uv-managed Python has no CA bundle configured); returns status and size."""
    try:
        res = subprocess.run(["curl", "-sS", "-L", "--max-time", str(int(timeout)), "-o", "-",
                              "-w", "\n%{http_code} %{size_download} %{content_type}", url],
                             capture_output=True, timeout=timeout + 5)
    except subprocess.TimeoutExpired:
        return {"status": None, "error": "timeout"}
    if res.returncode != 0:
        return {"status": None, "error": res.stderr.decode(errors="replace").strip()[:200]}
    body, _, tail = res.stdout.rpartition(b"\n")
    code, size, ctype = tail.decode(errors="replace").split(" ", 2)
    return {"status": int(code), "bytes": int(size), "contentType": ctype}


def tile_xy(lat: float, lon: float, z: int) -> tuple[int, int]:
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    y_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(y_rad)) / math.pi) / 2.0 * n)
    return x, y


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        pass


class StaticServer:
    """Serves spikes/web on http://127.0.0.1:<free port>/ (never file://)."""

    def __init__(self, root: Path):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=str(root)))
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> str:
        self._thread.start()
        return self.url

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


# ----------------------------------------------------------------------------- child: one run

def run_single(provider: str, variant: str, width: int, height: int, shadows: bool, google_path: str) -> dict:
    from playwright.sync_api import sync_playwright

    env = load_env()
    # google3d via ion uses the ion token only; google3d via key uses the Google key only (no ion).
    token = env.get("CESIUM_ION_TOKEN") if (provider == "cesium" or (provider == "google3d" and google_path == "ion")) else None
    google_key = env.get("GOOGLE_MAPS_API_KEY") if (provider == "google3d" and google_path == "key") else None
    suffix = "" if (width, height) == (1920, 1080) else f"-{width}x{height}"
    path_tag = f"-{google_path}" if provider == "google3d" else ""
    tag = f"{provider}{path_tag}-{variant}{suffix}{'-shadows' if shadows else ''}"

    rec: dict = {"tag": tag, "provider": provider, "google_path": google_path if provider == "google3d" else None,
                 "variant": variant, "viewport": [width, height],
                 "shadows": shadows, "error": None, "console": [], "pageerrors": []}
    track = read_track(GPX)
    rec["track_points"] = len(track)
    lats = [p[0] for p in track]
    lons = [p[1] for p in track]
    all_pts = [[lon, lat] for lat, lon in zip(lats, lons)]
    five = five_indices(track)

    if provider == "swisstopo":
        rec["layer_json"] = _fetch_layer_json()
        rec["imagery_probe"] = _probe_imagery(lats[0], lons[0])

    cfg = {
        "provider": provider,
        "ionToken": token,
        "googleKey": google_key,
        "width": width, "height": height, "scale": min(width, height) / 1080.0,
        "quality": {"globeSse": 2.0, "tilesetSse": 16.0, "msaa": 4, "fxaa": True, "tileCacheSize": 1000},
        "lighting": {"enable": shadows, "shadows": shadows},
        "terrainSampleLevel": None,
        "style": {"trackWidthPx": TRACK_WIDTH_PX, "restColor": [255, 255, 255, 120],
                  "accentColor": [255, 107, 53, 255], "markerSizePx": MARKER_PX, "showRemaining": True},
        "debug": False,
    }

    spec = VARIANTS[variant]
    launch = {"headless": spec["headless"], "args": COMMON_ARGS + spec["args"]}
    if spec["channel"]:
        launch["channel"] = spec["channel"]
    rec["launch"] = {"headless": launch["headless"], "channel": spec["channel"], "args": spec["args"]}

    server = StaticServer(WEB_DIR)
    base_url = server.start()
    try:
        with sync_playwright() as pw:
            browser = None
            try:
                t = time.perf_counter()
                browser = pw.chromium.launch(**launch)
                rec["launch_ms"] = (time.perf_counter() - t) * 1000
                ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
                page = ctx.new_page()
                page.on("console", lambda m: rec["console"].append({"type": m.type, "text": redact(m.text)[:300]})
                        if m.type in ("error", "warning") else None)
                page.on("pageerror", lambda e: rec["pageerrors"].append(str(e)[:500]))
                page.on("response", lambda r: rec.setdefault("failed_responses", []).append(
                    {"status": r.status, "url": redact(r.url)[:200]}) if r.status >= 400 else None)
                _drive(page, rec, cfg, base_url, track, lats, lons, all_pts, five, provider, shadows, tag)
            except Exception as e:  # recorded, not raised: the parent still gets a JSON record
                rec["error"] = f"{type(e).__name__}: {str(e)[:800]}"
            finally:
                if browser is not None:
                    browser.close()
    finally:
        server.stop()
    return rec


def _step(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


def _drive(page, rec, cfg, base_url, track, lats, lons, all_pts, five, provider, shadows, tag):
    t = time.perf_counter()
    _step("goto")
    page.goto(f"{base_url}index.html?v={CESIUM_VERSION}", wait_until="load")
    page.wait_for_function("window.spikeReady === true || !!window.spikeError", timeout=60_000)
    spike_error = page.evaluate("window.spikeError || null")
    rec["cesium_load_ms"] = (time.perf_counter() - t) * 1000
    if spike_error:
        raise RuntimeError(spike_error)

    _step("init start")
    init = page.evaluate("cfg => window.spike.init(cfg)", cfg)
    _step("init done")
    rec["init"] = init
    rec["heap_after_init"] = page.evaluate("() => performance.memory ? performance.memory.usedJSHeapSize : null")

    if provider == "swisstopo":
        maxzoom = rec["layer_json"].get("maxzoom") or 17  # layer.json maxzoom
        levels = list(range(int(maxzoom), 9, -1))
        five_pts = [all_pts[i] for _, i in five]
        probe = page.evaluate("([p, l]) => window.spike.probeLevels(p, l)", [five_pts, levels])
        rec["level_probe"] = probe
        full = [r["level"] for r in probe if r.get("valid") == len(five_pts)]
        if not full:
            raise RuntimeError("no sampleTerrain level returned heights for all 5 points")
        chosen = max(full)
        page.evaluate("L => window.spike.setSampleLevel(L)", chosen)
        rec["terrain_sample_level"] = chosen

    _step("sampleHeights")
    t = time.perf_counter()
    raw = page.evaluate("pts => window.spike.sampleHeights(pts)", all_pts)
    _step("sampleHeights done")
    rec["sample_all_ms"] = (time.perf_counter() - t) * 1000
    rec["sample_null_count"] = sum(1 for v in raw if v is None)
    surface = fill_missing(raw)
    rec["heights"] = [{
        "label": label, "lat": lats[i], "lon": lons[i], "gpx_ele_msl": track[i][2],
        "provider_h": raw[i], "provider_minus_gpx": (raw[i] - track[i][2]) if raw[i] is not None else None,
    } for label, i in five]

    frames = build_frames(track, surface, SHADOW_TIME if shadows else None)
    track_json = {"lon": lons, "lat": lats, "h": [h + TRACK_HEIGHT_OFFSET_M for h in surface]}
    t = time.perf_counter()
    rec["scene"] = page.evaluate(
        "([t, m, w]) => window.spike.initScene(t, m, w)",
        [track_json, frames[0]["marker"], TRACK_WIDTH_PX * cfg["scale"]])
    rec["scene_ms"] = (time.perf_counter() - t) * 1000

    if shadows:
        rec["lighting"] = page.evaluate("t => window.spike.setLighting(t)", SHADOW_TIME)

    opts = {"timeoutMs": 30_000, "stableIterations": 3}
    per_frame = []
    flight_t0 = time.perf_counter()
    first_loaded_ms = None
    shots = {}
    for f in frames:
        t_wall = time.perf_counter()
        st = page.evaluate("([f, o]) => window.spike.renderFrame(f, o)", [f, opts])
        shot = None
        shot_ms = None
        if f["index"] in ((0,) if shadows else SCREENSHOT_FRAMES):
            t_shot = time.perf_counter()
            jpeg = page.screenshot(type="jpeg", quality=90)
            shot_ms = (time.perf_counter() - t_shot) * 1000
            name = f"{tag}-{f['index']:02d}.jpg"
            (OUT / name).write_bytes(jpeg)
            shot = {"file": f"spikes/out/{name}", "bytes": len(jpeg), "shot_ms": round(shot_ms, 1),
                    "stats": image_stats(jpeg)}
            shots[f["index"]] = shot
        if st["tilesLoaded"] and first_loaded_ms is None:
            first_loaded_ms = (time.perf_counter() - flight_t0) * 1000
        per_frame.append({"index": f["index"], "ms": round(st["ms"], 2), "iterations": st["iterations"],
                          "tilesLoaded": st["tilesLoaded"], "wall_ms": round((time.perf_counter() - t_wall) * 1000, 2),
                          "shot": shot})

    if not shadows:
        rec["credits"] = page.evaluate("() => window.spike.credits()")
        rec["credit_container_present"] = page.evaluate("() => !!document.querySelector('.cesium-widget-credits')")
        rec["credits_full"] = page.evaluate("() => window.spike.creditsFull()")
        rec["google_logo_img"] = page.evaluate(
            "() => { const i = document.querySelector('.cesium-widget-credits img'); return i ? (i.src || 'img') : null; }")
    rec["heap_after_flight"] = page.evaluate("() => performance.memory ? performance.memory.usedJSHeapSize : null")
    rec["frames"] = per_frame
    ms = [f["ms"] for f in per_frame]
    rec["summary"] = {
        "frame0_ms": per_frame[0]["ms"],
        "mean_ms": round(sum(ms) / len(ms), 2),
        "p95_ms": round(p95(ms), 2),
        "mean_iterations": round(sum(f["iterations"] for f in per_frame) / len(per_frame), 2),
        "loaded_frames": sum(1 for f in per_frame if f["tilesLoaded"]),
        "loaded_pct": round(100.0 * sum(1 for f in per_frame if f["tilesLoaded"]) / len(per_frame), 1),
        "first_loaded_ms_since_flight_start": None if first_loaded_ms is None else round(first_loaded_ms, 1),
        "flight_wall_s": round(time.perf_counter() - flight_t0, 2),
    }
    rec["shots"] = {str(k): v for k, v in shots.items()}


def _fetch_layer_json() -> dict:
    r = http_status(SWISS_LAYER_JSON)
    out = {"http": {k: r[k] for k in ("status", "bytes", "contentType", "error") if k in r}}
    if r.get("status") == 200:
        data = json.loads(subprocess.run(["curl", "-sS", "-L", "--max-time", "20", SWISS_LAYER_JSON],
                                         capture_output=True, check=True).stdout)
        out.update({
            "maxzoom": data.get("maxzoom"), "minzoom": data.get("minzoom"),
            "extensions": data.get("extensions"), "format": data.get("format"),
            "available_present": "available" in data,
            "keys": sorted(data.keys()),
        })
    return out


def _probe_imagery(lat: float, lon: float) -> dict:
    res = {}
    for z in (14, 18):
        x, y = tile_xy(lat, lon, z)
        res[f"z{z}"] = {"url": SWISS_IMAGERY.format(z=z, x=x, y=y), **http_status(SWISS_IMAGERY.format(z=z, x=x, y=y))}
    return res


# ----------------------------------------------------------------------------- parent

def main() -> int:
    ap = argparse.ArgumentParser(description="CesiumJS headless rendering spike (WP-01).")
    ap.add_argument("--provider", choices=[*PROVIDERS, "all"], default="all",
                    help="cesium and google3d need CESIUM_ION_TOKEN in .env (skipped otherwise)")
    ap.add_argument("--variant", choices=[*VARIANTS, "all"], default="all",
                    help="A headless shell, B new headless (metal), C installed Chrome, D headed (opens a window)")
    ap.add_argument("--size", default="1920x1080", help="viewport WxH, e.g. 1080x1920")
    ap.add_argument("--shadows", action="store_true",
                    help="shadows test: sun + terrain shadows at 2026-12-18T09:00Z (swisstopo only)")
    ap.add_argument("--google-path", choices=["ion", "key"], default="ion",
                    help="google3d only: ion = tileset via Cesium ion token; key = GOOGLE_MAPS_API_KEY, no ion")
    ap.add_argument("--_child", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()

    try:
        width, height = (int(x) for x in args.size.lower().split("x"))
    except ValueError:
        ap.error("--size must look like 1920x1080")

    if args._child:
        if args.provider == "all" or args.variant == "all":
            ap.error("child mode needs a single provider and variant")
        rec = run_single(args.provider, args.variant, width, height, args.shadows, args.google_path)
        RUNS.mkdir(parents=True, exist_ok=True)
        (RUNS / f"{rec['tag']}.json").write_text(json.dumps(rec, indent=2, default=str))
        return 0 if rec["error"] is None else 1

    OUT.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    env = load_env()
    have = {"cesium": bool(env.get("CESIUM_ION_TOKEN")), "swisstopo": True,
            "google3d": bool(env.get("GOOGLE_MAPS_API_KEY" if args.google_path == "key" else "CESIUM_ION_TOKEN"))}
    providers = PROVIDERS if args.provider == "all" else [args.provider]
    variants = list(VARIANTS) if args.variant == "all" else [args.variant]

    results = []
    for prov in providers:
        if not have[prov]:
            print(f"SKIP {prov}: CESIUM_ION_TOKEN not set (token-dependent, pending)")
            continue
        for var in variants:
            if prov == "google3d" and args.variant == "all":
                print("SKIP google3d with --variant all: run google3d explicitly (quota: 2 sessions total)")
                break
            if var == "D":
                print("NOTE variant D opens a visible browser window on the desktop")
            suffix = "" if (width, height) == (1920, 1080) else f"-{width}x{height}"
            path_tag = f"-{args.google_path}" if prov == "google3d" else ""
            tag = f"{prov}{path_tag}-{var}{suffix}{'-shadows' if args.shadows else ''}"
            cmd = [sys.executable, str(Path(__file__).resolve()), "--_child", "--provider", prov,
                   "--variant", var, "--size", args.size, "--google-path", args.google_path] + (["--shadows"] if args.shadows else [])
            print(f"RUN  {tag} ...", flush=True)
            t = time.perf_counter()
            with open(LOGS / f"{tag}.log", "w") as log:
                proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                        cwd=str(REPO_ROOT))
                try:
                    rc = proc.wait(timeout=RUN_TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
                    rc = "hang"
            path = RUNS / f"{tag}.json"
            if path.exists():
                rec = json.loads(path.read_text())
            else:
                rec = {"tag": tag, "provider": prov, "variant": var, "viewport": [width, height],
                       "error": f"no result (exit {rc}; {'hangs, killed after ' + str(RUN_TIMEOUT_S) + ' s' if rc == 'hang' else 'crashed'})"}
            rec["wall_s"] = round(time.perf_counter() - t, 1)
            results.append(rec)
            print(_line(rec), flush=True)

    (OUT / "summary.json").write_text(json.dumps(results, indent=2, default=str))
    print(f"wrote {OUT / 'summary.json'}")
    return 0


def _line(rec: dict) -> str:
    if rec.get("error"):
        return f"  {rec['tag']}: ERROR {rec['error'][:300]}"
    s, init = rec["summary"], rec["init"]
    bright = [f"{k}:{v['stats']['mean']}/{v['stats']['std']}" for k, v in rec["shots"].items() if v.get("stats")]
    return (f"  {rec['tag']}: {init['webgl']['renderer']} | init {init['initMs']:.0f} ms | frame0 {s['frame0_ms']:.0f} ms "
            f"| mean {s['mean_ms']:.0f} p95 {s['p95_ms']:.0f} ms | loaded {s['loaded_pct']}% | "
            f"brightness(mean/std) {' '.join(bright)} | wall {rec['wall_s']} s")


if __name__ == "__main__":
    sys.exit(main())
