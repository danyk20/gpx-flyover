"""CesiumJS renderer (WP-06): drives CesiumJS in headless Chromium through the Playwright sync API.

Contract: docs/plan/03-cesium-js-api.md. Playwright's sync API is not thread-safe: every method must be called
from the thread that called open().
"""

from __future__ import annotations

import base64
import errno
import io
import logging
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

import numpy as np
from PIL import Image, ImageDraw
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from gpxflyover.config import LightingConfig, RendererConfig, TrackStyleConfig
from gpxflyover.enrich.photos import load_photo_image
from gpxflyover.models import FrameRenderSpec, RenderStats, SceneSpec
from gpxflyover.render.base import GroundSource, Renderer
from gpxflyover.render.cesium.providers import ProviderError, build_init_config
from gpxflyover.render.cesium.server import StaticServer

try:
    import fcntl
except ImportError:  # Windows: no POSIX file locks; the shared profile is used without a lock, as before
    fcntl = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"
_PROFILE_DIRNAME = "chromium-profile"  # persistent Chromium profile inside the cache dir
_PROFILE_LOCK_NAME = "chromium-profile.lock"  # flock target that guards _PROFILE_DIRNAME
HEAP_LIMIT_BYTES = 1_500_000_000  # recycle the page when the JS heap is above this (03 §9.10)
HEAP_CHECK_EVERY_FRAMES = 100
SAMPLE_BATCH = 1000  # points per sampleHeights call (terrain providers)
SAMPLE_BATCH_GOOGLE = 200  # google3d samples are slower and pump the render loop
PAGE_LOAD_TIMEOUT_MS = 60_000
_EXTRA_BROWSER_ARGS = (
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
)
_REDACT_RE = re.compile(r"(?<!\w)(key|access_token|token)=[^&\s\"'<>]*", re.IGNORECASE)
_HEAP_JS = "() => (performance.memory ? performance.memory.usedJSHeapSize : null)"
_PLACEHOLDER_RGB = (255, 107, 53)  # pin colour used when a photo thumbnail cannot be made (WP-17)
_THUMB_SUPERSAMPLE = 4  # the circular mask is drawn at 4x and downsampled for a smooth edge
_THUMB_RING_BASE_PX = 16  # ring width = max(2, px // 16)


def _redact(text: str) -> str:
    """Hide the values of key=, access_token= and token= (Google request URLs carry the key; 03 §2)."""
    return _REDACT_RE.sub(lambda m: f"{m.group(1)}=***", text)


def _image_type(out_path: Path) -> str:
    suffix = out_path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        return "jpeg"
    if suffix == ".png":
        return "png"
    raise ValueError(f"frame output must be .jpg or .png, got {out_path.name!r}")


def _utc_text(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        raise ValueError("frame time must be timezone-aware (UTC)")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_atomic(path: Path, data: bytes) -> None:
    """Write via a .tmp sibling and os.replace, so readers never see a partial JPEG."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _fill_from_neighbours(values: np.ndarray) -> np.ndarray:
    """Replace NaN entries by the value of the nearest valid entry (index distance)."""
    valid = np.isfinite(values)
    if not valid.any():
        raise ProviderError("could not sample any terrain height for the track; check the provider and network")
    if valid.all():
        return values
    good = np.flatnonzero(valid)
    bad = np.flatnonzero(~valid)
    pos = np.searchsorted(good, bad)
    after = good[np.minimum(pos, good.size - 1)]
    before = good[np.maximum(pos - 1, 0)]
    nearest = np.where(np.abs(bad - before) <= np.abs(after - bad), before, after)
    filled = values.copy()
    filled[bad] = values[nearest]
    return filled


def _center_square(img: Image.Image) -> Image.Image:
    width, height = img.size
    side = min(width, height)
    left = (width - side) // 2
    top = (height - side) // 2
    return img.crop((left, top, left + side, top + side))


def _round_pin(square: Image.Image, px: int) -> Image.Image:
    """Circular RGBA pin of px x px: photo inside a circle, white ring, smooth edge (drawn at 4x, then reduced)."""
    big = _THUMB_SUPERSAMPLE * px
    ring = _THUMB_SUPERSAMPLE * max(2, px // _THUMB_RING_BASE_PX)
    body = square.resize((big, big), Image.Resampling.LANCZOS).convert("RGBA")
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    body.putalpha(mask)
    ring_layer = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ring_layer)
    draw.ellipse((0, 0, big - 1, big - 1), fill=(255, 255, 255, 255))
    draw.ellipse((ring, ring, big - 1 - ring, big - 1 - ring), fill=(0, 0, 0, 0))
    body = Image.alpha_composite(body, ring_layer)
    return body.resize((px, px), Image.Resampling.LANCZOS)


def _thumb_data_url(path: Path, px: int) -> str:
    """PNG data URL of a round photo pin, px x px (WP-17). A photo that cannot be read gives an orange disc."""
    if px < 1:
        raise ValueError(f"thumbnail size must be at least 1 px, got {px}")
    try:
        photo = load_photo_image(path, 2 * px, 2 * px)
        square = _center_square(photo)
    except Exception as exc:  # noqa: BLE001 - a pin must always exist; the reason is logged
        logger.warning("photo %s could not be read (%s); using a placeholder pin", path.name, exc)
        square = Image.new("RGB", (px, px), _PLACEHOLDER_RGB)
    buffer = io.BytesIO()
    _round_pin(square, px).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _scene_payload(scene: SceneSpec, thumb_px: int) -> dict[str, Any]:
    """loadScene argument (03 §3): track, labels, photo pins and the start time."""
    n = len(scene.lat)
    for name, arr in (("lon", scene.lon), ("height_m", scene.height_m), ("segment", scene.segment)):
        if len(arr) != n:
            raise ValueError(f"SceneSpec.{name} has length {len(arr)}, expected {n}")
    if not np.all(np.isfinite(scene.height_m)):
        raise ValueError("SceneSpec.height_m must be finite")
    colors = None
    if scene.colors_rgba is not None:
        if scene.colors_rgba.shape != (n, 4):
            raise ValueError(f"SceneSpec.colors_rgba must have shape ({n}, 4)")
        colors = scene.colors_rgba.astype(int).tolist()
    track = {
        "lon": np.round(scene.lon, 7).tolist(),
        "lat": np.round(scene.lat, 7).tolist(),
        "h": np.round(scene.height_m, 2).tolist(),
        "segment": scene.segment.astype(int).tolist(),
        "colors": colors,
    }
    return {
        "track": track,
        "labels": _label_payload(scene),
        "photos": _photo_payload(scene, thumb_px),
        "startUtc": _utc_text(scene.start_utc),
    }


def _label_payload(scene: SceneSpec) -> list[dict[str, Any]]:
    if not scene.labels:
        return []
    if scene.label_heights_m is None or len(scene.label_heights_m) != len(scene.labels):
        logger.warning("label heights missing or of the wrong length; no place labels are drawn")
        return []
    out = []
    for i, label in enumerate(scene.labels):
        ele = None if label.ele_m is None or not np.isfinite(label.ele_m) else int(round(label.ele_m))
        out.append(
            {
                "id": i,
                "name": label.name,
                "kind": label.kind,
                "lon": round(label.lon, 7),
                "lat": round(label.lat, 7),
                "h": round(float(scene.label_heights_m[i]), 2),
                "ele": ele,
            }
        )
    return out


def _photo_payload(scene: SceneSpec, thumb_px: int) -> list[dict[str, Any]]:
    """Photo pins sit on the track point the photo belongs to (photo.lat/lon may be absent)."""
    if not scene.photos:
        return []
    if scene.photo_heights_m is None or len(scene.photo_heights_m) != len(scene.photos):
        logger.warning("photo heights missing or of the wrong length; no photo pins are drawn")
        return []
    out = []
    for i, photo in enumerate(scene.photos):
        j = photo.point_index
        out.append(
            {
                "id": i,
                "lon": round(float(scene.lon[j]), 7),
                "lat": round(float(scene.lat[j]), 7),
                "h": round(float(scene.photo_heights_m[i]), 2),
                "thumb": _thumb_data_url(photo.path, thumb_px),
            }
        )
    return out


def _frame_payload(spec: FrameRenderSpec) -> dict[str, Any]:
    pose = spec.pose
    return {
        "index": int(spec.index),
        "camera": {
            "lon": float(pose.lon),
            "lat": float(pose.lat),
            "h": float(pose.height_m),
            "heading": float(pose.heading_deg),
            "pitch": float(pose.pitch_deg),
            "roll": float(pose.roll_deg),
            "fov": float(pose.fov_deg),
        },
        "progressIndex": int(spec.point_index),
        "marker": {
            "lon": float(spec.marker_lon),
            "lat": float(spec.marker_lat),
            "h": float(spec.marker_height_m),
        },
        "utc": _utc_text(spec.utc),
        "visiblePhotos": [int(i) for i in spec.visible_photos],
    }


class CesiumRenderer(Renderer):
    def __init__(
        self,
        renderer: RendererConfig,
        lighting: LightingConfig,
        track_style: TrackStyleConfig,
        width: int,
        height: int,
        cache_dir: Path,
        jpeg_quality: int = 92,
    ) -> None:
        if width < 2 or height < 2:
            raise ValueError(f"renderer size must be at least 2x2 px, got {width}x{height}")
        self.renderer_config = renderer
        self.lighting = lighting
        self.track_style = track_style
        self.width = width
        self.height = height
        self.cache_dir = Path(cache_dir)
        self.jpeg_quality = jpeg_quality
        self._server: StaticServer | None = None
        self._base_url = ""
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._init_cfg: dict[str, Any] | None = None
        self._scene_payload: dict[str, Any] | None = None
        self._webgl: dict[str, str] = {}
        self._page_error: str | None = None
        self._frames_rendered = 0
        self._profile_lock_handle: TextIO | None = None  # held from the first persistent launch until close()
        self._profile_disabled = False  # sticky for this instance: lock busy or launch failed -> fresh profile

    # ------------------------------------------------------------------ lifecycle
    def webgl_info(self) -> dict[str, str]:  # {"vendor", "renderer", "cesiumVersion"} after open()
        return dict(self._webgl)

    def open(self) -> None:
        """Start the static server, Chromium and CesiumJS. Idempotent."""
        if self._page is not None:
            return
        self._init_cfg = build_init_config(
            self.renderer_config, self.lighting, self.track_style, self.width, self.height
        )
        try:
            self._server = StaticServer(WEB_DIR)
            self._base_url = self._server.start()
            self._playwright = sync_playwright().start()
            self._start_page()
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        """Close page, context, browser, Playwright and server. Safe to call twice and after a failed open()."""
        self._close_page_and_context()
        if self._browser is not None:
            _quietly(self._browser.close)
            self._browser = None
        if self._playwright is not None:
            _quietly(self._playwright.stop)
            self._playwright = None
        if self._server is not None:
            _quietly(self._server.stop)
            self._server = None
        self._page_error = None
        # Released last: the persistent Chromium must be fully gone before another render may take the profile.
        self._release_profile_lock()

    def _start_page(self) -> None:
        """Create a page on the page's own context, load index.html, run init and (if any) the last scene."""
        if self._playwright is None or self._init_cfg is None:
            raise RuntimeError("renderer is not configured; call open()")
        cfg = self.renderer_config
        viewport = {"width": self.width, "height": self.height}
        self._context = self._create_context(viewport, self._launch_options())
        page = self._context.new_page()
        page.on("console", self._on_console)
        page.on("pageerror", self._on_page_error)
        self._page = page
        page.goto(f"{self._base_url}index.html?v={cfg.cesium_version}")
        page.wait_for_function("window.gpxflyReady === true || !!window.gpxflyError", timeout=PAGE_LOAD_TIMEOUT_MS)
        load_error = page.evaluate("window.gpxflyError || null")
        if load_error:
            raise RuntimeError(f"CesiumJS did not load: {_redact(str(load_error))}")
        try:
            info = page.evaluate("cfg => window.gpxfly.init(cfg)", self._init_cfg)
        except Exception as exc:
            raise ProviderError(f"CesiumJS init failed: {_redact(str(exc))}") from None
        self._record_webgl(info)
        if self._scene_payload is not None:
            page.evaluate("scene => window.gpxfly.loadScene(scene)", self._scene_payload)
        self._raise_page_error()

    def _record_webgl(self, info: dict[str, Any]) -> None:
        webgl = info.get("webgl") or {}
        self._webgl = {
            "vendor": str(webgl.get("vendor") or ""),
            "renderer": str(webgl.get("renderer") or ""),
            "cesiumVersion": str(info.get("cesiumVersion") or ""),
        }
        logger.info("WebGL renderer: %s (%s)", self._webgl["renderer"], self._webgl["vendor"])
        if info.get("coarseParentFilter") is False:
            logger.warning(
                "CesiumJS %s lacks the 3D Tiles internals the coarse-tile filter needs; Google 3D frames may show "
                "flat low-detail patches over the terrain",
                self._webgl["cesiumVersion"] or "?",
            )
        if "swiftshader" in self._webgl["renderer"].lower():
            logger.warning(
                "WebGL runs in software (SwiftShader), frames will be very slow; "
                "use renderer.browser_channel 'chromium' and a GPU-capable browser_args list"
            )

    def _launch_options(self) -> dict[str, Any]:
        cfg = self.renderer_config
        launch: dict[str, Any] = {"headless": cfg.headless, "args": [*cfg.browser_args, *_EXTRA_BROWSER_ARGS]}
        if cfg.browser_channel != "default":
            launch["channel"] = cfg.browser_channel
        return launch

    def _uses_profile(self) -> bool:
        return self.renderer_config.persistent_cache and self.renderer_config.provider != "google3d"

    def _create_context(self, viewport: dict[str, int], launch: dict[str, Any]) -> BrowserContext:
        """Browser context for one page: the persistent profile when it is free, else a fresh (non-persistent) one.

        A busy profile (another render holds its lock) or a failing persistent launch switches this renderer to
        fresh contexts for the rest of its life; a failing fresh launch raises as before.
        """
        if self._playwright is None:
            raise RuntimeError("renderer is not configured; call open()")
        if self._uses_profile() and self._lock_profile():
            profile = self.cache_dir / _PROFILE_DIRNAME
            profile.mkdir(parents=True, exist_ok=True)
            try:
                return self._playwright.chromium.launch_persistent_context(
                    str(profile), viewport=viewport, device_scale_factor=1, **launch
                )
            except Exception as exc:  # noqa: BLE001 - any launch failure falls back; the reason is logged
                logger.warning(
                    "the browser cache %s could not be opened (%s); this render uses a fresh browser profile",
                    profile,
                    _first_line(_redact(str(exc))),
                )
                self._profile_disabled = True
                self._release_profile_lock()
        if self._browser is None or not self._browser.is_connected():
            self._browser = self._playwright.chromium.launch(**launch)
        return self._browser.new_context(viewport=viewport, device_scale_factor=1)

    def _lock_profile(self) -> bool:
        """True when this renderer holds the profile lock (or no lock is possible here). Decided once per instance."""
        if self._profile_disabled:
            return False
        if self._profile_lock_handle is not None or fcntl is None:
            return True
        profile = self.cache_dir / _PROFILE_DIRNAME
        lock_path = self.cache_dir / _PROFILE_LOCK_NAME
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            handle = _try_profile_lock(lock_path)
        except OSError as exc:
            logger.warning("could not lock %s (%s); this render uses a fresh browser profile", lock_path, exc)
            self._profile_disabled = True
            return False
        if handle is None:
            logger.info(
                "the browser cache %s is in use by another render; this render uses a fresh browser profile "
                "(tiles are downloaded again)",
                profile,
            )
            self._profile_disabled = True
            return False
        self._profile_lock_handle = handle
        return True

    def _release_profile_lock(self) -> None:
        if self._profile_lock_handle is not None:
            handle, self._profile_lock_handle = self._profile_lock_handle, None
            _quietly(handle.close)

    def _close_page_and_context(self) -> None:
        if self._page is not None:
            _quietly(self._page.close)
            self._page = None
        if self._context is not None:
            _quietly(self._context.close)
            self._context = None

    def _recycle_page(self) -> None:
        """Replace the page (and its JS heap); the browser process stays up unless a profile context is used."""
        logger.warning("recycling the Cesium page to release JS heap memory")
        self._close_page_and_context()
        self._start_page()

    # ------------------------------------------------------------------ browser events
    def _on_console(self, msg: Any) -> None:
        text = _redact(str(msg.text))
        if msg.type == "error":
            logger.error("browser: %s", text)
        else:
            logger.debug("browser %s: %s", msg.type, text)

    def _on_page_error(self, exc: Any) -> None:
        self._page_error = _redact(str(exc))

    def _raise_page_error(self) -> None:
        if self._page_error is not None:
            message, self._page_error = self._page_error, None
            raise RuntimeError(f"browser page error: {message}")

    def _require_page(self) -> Page:
        if self._page is None:
            raise RuntimeError("CesiumRenderer is not open; call open() first")
        self._raise_page_error()
        return self._page

    # ------------------------------------------------------------------ rendering API
    def sample_heights(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """Surface heights (m, renderer frame) at 1-D lat/lon arrays in degrees; NaN filled from neighbours."""
        batch = SAMPLE_BATCH_GOOGLE if self.renderer_config.provider == "google3d" else SAMPLE_BATCH
        heights = self._sample("sampleHeights", lat, lon, batch)
        if heights is None:
            raise ProviderError("sampleHeights returned no heights")
        return _fill_from_neighbours(heights) if heights.size else heights

    def sample_ground_heights(self, lat: np.ndarray, lon: np.ndarray, source: GroundSource) -> np.ndarray | None:
        """Heights (m) of a bare-ground model in its own vertical frame, NaN filled from neighbours; None when the
        model is not available ("world" needs CESIUM_ION_TOKEN) or no sample succeeds. See Renderer."""
        if source not in ("swisstopo", "world"):
            raise ValueError(f"unknown ground source {source!r}")
        heights = self._sample("sampleGroundHeights", lat, lon, SAMPLE_BATCH, source)
        if heights is None or not heights.size:
            return heights
        if not np.isfinite(heights).any():
            return None
        return _fill_from_neighbours(heights)

    def _sample(self, function: str, lat: np.ndarray, lon: np.ndarray, batch: int, *args: str) -> np.ndarray | None:
        """Raw heights from window.gpxfly[function](points, *args) in batches: NaN where a sample failed, None if
        the function answered null."""
        page = self._require_page()
        lat_arr = np.asarray(lat, dtype=np.float64)
        lon_arr = np.asarray(lon, dtype=np.float64)
        if lat_arr.ndim != 1 or lat_arr.shape != lon_arr.shape:
            raise ValueError("lat and lon must be 1-D arrays of equal length")
        if not (np.all(np.isfinite(lat_arr)) and np.all(np.isfinite(lon_arr))):
            raise ValueError("lat and lon must be finite")
        n = lat_arr.size
        heights = np.full(n, np.nan, dtype=np.float64)
        for start in range(0, n, batch):
            stop = min(start + batch, n)
            pts = np.stack([lon_arr[start:stop], lat_arr[start:stop]], axis=1).tolist()
            values = page.evaluate(f"([pts, args]) => window.gpxfly.{function}(pts, ...args)", [pts, list(args)])
            if values is None:
                return None
            if len(values) != stop - start:
                raise ProviderError(f"{function} returned {len(values)} values for {stop - start} points")
            heights[start:stop] = [np.nan if v is None else float(v) for v in values]
        return heights

    def load_scene(self, scene: SceneSpec) -> None:
        """Upload the track, place labels and photo pins (WP-17). Call after open(); a 2nd call replaces it."""
        page = self._require_page()
        thumb_px = max(1, round(96 * min(self.width, self.height) / 1080))
        payload = _scene_payload(scene, thumb_px)
        page.evaluate("scene => window.gpxfly.loadScene(scene)", payload)
        self._scene_payload = payload

    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        """Render one frame, wait for tiles, and write it atomically to out_path (.jpg or .png)."""
        page = self._require_page()
        image_type = _image_type(out_path)
        if self._frames_rendered > 0 and self._frames_rendered % HEAP_CHECK_EVERY_FRAMES == 0:
            self._check_heap()
            page = self._require_page()
        cfg = self.renderer_config
        frame = _frame_payload(spec)
        opts = {"timeoutMs": round(cfg.tile_timeout_s * 1000), "stableIterations": cfg.stable_iterations}
        t0 = time.perf_counter()
        result = page.evaluate("([f, o]) => window.gpxfly.renderFrame(f, o)", [frame, opts])
        if image_type == "jpeg":
            data = page.screenshot(type="jpeg", quality=self.jpeg_quality)
        else:
            data = page.screenshot(type="png")
        _write_atomic(out_path, data)
        wall_ms = (time.perf_counter() - t0) * 1000.0
        stats = RenderStats(
            index=spec.index,
            wall_ms=wall_ms,
            iterations=int(result["iterations"]),
            tiles_loaded=bool(result["tilesLoaded"]),
            camera_moved=bool(result.get("cameraMoved", False)),
        )
        if not stats.tiles_loaded:
            logger.warning(
                "frame %d: tiles still loading after %.0f ms; the frame may be blurry", spec.index, opts["timeoutMs"]
            )
        if stats.camera_moved:
            logger.warning(
                "frame %d: the camera moved off its pose while tiles loaded; the frame is redone", spec.index
            )
        self._frames_rendered += 1
        logger.debug(
            "frame %d rendered in %.0f ms (%d iterations, %d coarse 3D tiles left out)",
            spec.index,
            wall_ms,
            stats.iterations,
            int(result.get("coarseTilesDropped") or 0),
        )
        return stats

    def attribution(self) -> list[str]:
        """Credit lines currently shown in the frame (on-screen and data-attribution list)."""
        if self._page is None:
            return []
        lines = self._require_page().evaluate("() => window.gpxfly.credits()")
        return [str(line) for line in lines]

    # ------------------------------------------------------------------ heap guard
    def _js_heap_bytes(self) -> int | None:
        """JS heap in bytes (performance.memory), or None when the browser does not expose it."""
        value = self._require_page().evaluate(_HEAP_JS)
        return None if value is None else int(value)

    def _check_heap(self) -> None:
        used = self._js_heap_bytes()
        if used is None:
            return
        logger.debug("JS heap after %d frames: %.1f MB", self._frames_rendered, used / 1e6)
        if used > HEAP_LIMIT_BYTES:
            logger.warning("JS heap is %.0f MB (limit %.0f MB)", used / 1e6, HEAP_LIMIT_BYTES / 1e6)
            self._recycle_page()


def _first_line(text: str) -> str:
    lines = text.strip().splitlines()
    return lines[0] if lines else "unknown error"


def _try_profile_lock(lock_path: Path) -> TextIO | None:
    """Take an exclusive, non-blocking flock on lock_path (POSIX only).

    Returns the open lock file (keep it open; closing it releases the lock), or None when another
    process or renderer holds the lock. The OS drops the lock when the process dies, so no stale locks remain.
    """
    if fcntl is None:
        raise RuntimeError("file locks are not available on this platform")
    handle = lock_path.open("a")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
            return None
        raise
    return handle


def _quietly(action: Any) -> None:
    """Run a cleanup action and log (at DEBUG) instead of raising."""
    try:
        action()
    except Exception:  # noqa: BLE001 - cleanup must not mask the original error
        logger.debug("cleanup step failed", exc_info=True)
