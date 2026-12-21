"""HUD compositor tests (WP-16)."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from conftest import make_frames, make_metrics, make_track
from PIL import Image

from gpxflyover.config import HudConfig
from gpxflyover.hud.compositor import HudCompositor, build_hud_context, compose_frames
from gpxflyover.hud.layouts import LAYOUTS, layout_for, to_pixels
from gpxflyover.video.encoder import FfmpegWriter, probe_video

FORMAT_SIZE = {"landscape": (1920, 1080), "vertical": (1080, 1920), "square": (1080, 1080)}


def _context(width: int, height: int, cfg: HudConfig | None = None):
    track = make_track(n=301, dt=1.0, speed=3.0)
    metrics = make_metrics(track)
    return track, metrics, build_hud_context(track, metrics, [], cfg or HudConfig(), width, height, None)


@pytest.mark.parametrize("format_name", ["landscape", "vertical", "square"])
def test_overlay_has_size_and_empty_attribution_zone(format_name: str) -> None:
    width, height = FORMAT_SIZE[format_name]
    layout = layout_for(format_name)
    track, metrics, ctx = _context(width, height)
    compositor = HudCompositor(layout, ctx)
    states = make_frames(track, metrics, n_frames=4)
    overlay = compositor.render_overlay(states[2])

    assert overlay.mode == "RGBA"
    assert overlay.size == (width, height)
    zone = to_pixels(layout.attribution_zone, width, height)
    alpha = np.asarray(overlay)[zone.y : zone.y + zone.h, zone.x : zone.x + zone.w, 3]
    assert alpha.size > 0
    assert int(alpha.max()) == 0


@pytest.mark.parametrize("format_name", ["landscape", "vertical", "square"])
def test_composite_returns_rgb_of_same_size(format_name: str) -> None:
    width, height = FORMAT_SIZE[format_name]
    track, metrics, ctx = _context(width, height)
    compositor = HudCompositor(layout_for(format_name), ctx)
    state = make_frames(track, metrics, n_frames=4)[1]
    frame = Image.new("RGB", (width, height), (90, 120, 150))
    out = compositor.composite(frame, state)
    assert out.mode == "RGB"
    assert out.size == (width, height)


def test_composite_rejects_wrong_frame_size() -> None:
    track, metrics, ctx = _context(320, 180)
    compositor = HudCompositor(layout_for("landscape"), ctx)
    state = make_frames(track, metrics, n_frames=4)[0]
    with pytest.raises(ValueError):
        compositor.composite(Image.new("RGB", (640, 360)), state)


def test_disabled_minimap_leaves_minimap_box_transparent() -> None:
    width, height = FORMAT_SIZE["landscape"]
    layout = LAYOUTS["landscape"]
    track, metrics, ctx = _context(width, height)
    enabled = {"title", "stats", "elevation", "photo", "debug"}
    compositor = HudCompositor(layout, ctx, enabled=enabled)
    state = make_frames(track, metrics, n_frames=4)[2]
    overlay = np.asarray(compositor.render_overlay(state))
    box = to_pixels(next(p.box for p in layout.placements if p.widget == "minimap"), width, height)
    assert int(overlay[box.y : box.y + box.h, box.x : box.x + box.w, 3].max()) == 0


def test_debug_widget_drawn_only_when_enabled() -> None:
    width, height = FORMAT_SIZE["landscape"]
    layout = LAYOUTS["landscape"]
    track, metrics, ctx = _context(width, height)
    state = make_frames(track, metrics, n_frames=4)[2]
    box = to_pixels(next(p.box for p in layout.placements if p.widget == "debug"), width, height)

    without = np.asarray(HudCompositor(layout, ctx, enabled={"title"}).render_overlay(state))
    with_debug = np.asarray(HudCompositor(layout, ctx, enabled={"debug"}).render_overlay(state))
    assert int(without[box.y : box.y + box.h, box.x : box.x + box.w, 3].max()) == 0
    assert int(with_debug[box.y : box.y + box.h, box.x : box.x + box.w, 3].max()) > 0


class _ListWriter:
    """Stands in for FfmpegWriter: keeps the composited frames in memory."""

    def __init__(self) -> None:
        self.frames: list[np.ndarray] = []

    def write(self, frame: Image.Image) -> None:
        self.frames.append(np.asarray(frame.convert("RGB")).copy())


def _jpeg_frames(folder: Path, n: int, width: int, height: int) -> list[Path]:
    paths = []
    for i in range(n):
        image = Image.new("RGB", (width, height), (40 + 10 * i, 90, 160))
        path = folder / f"{i:06d}.jpg"
        image.save(path, quality=92)
        paths.append(path)
    return paths


def test_compose_frames_writes_all_frames_to_mp4(tmp_path: Path) -> None:
    width, height = 320, 180
    track, metrics, ctx = _context(width, height)
    compositor = HudCompositor(layout_for("landscape"), ctx)
    states = make_frames(track, metrics, n_frames=10)
    paths = _jpeg_frames(tmp_path, 10, width, height)
    out = tmp_path / "out.mp4"
    with FfmpegWriter(out, width, height, 10) as writer:
        compose_frames(paths, states, compositor, writer)
    info = probe_video(out)
    assert int(info["n_frames"]) == 10
    assert int(info["width"]) == width
    assert int(info["height"]) == height


def test_compose_frames_without_compositor_passes_frames_through(tmp_path: Path) -> None:
    width, height = 320, 180
    track, metrics, _ = _context(width, height)
    states = make_frames(track, metrics, n_frames=10)
    paths = _jpeg_frames(tmp_path, 10, width, height)
    out = tmp_path / "plain.mp4"
    with FfmpegWriter(out, width, height, 10) as writer:
        compose_frames(paths, states, None, writer)
    assert int(probe_video(out)["n_frames"]) == 10


def test_compose_frames_rejects_mismatched_lengths(tmp_path: Path) -> None:
    width, height = 320, 180
    track, metrics, _ = _context(width, height)
    states = make_frames(track, metrics, n_frames=10)
    paths = _jpeg_frames(tmp_path, 9, width, height)
    with pytest.raises(ValueError):
        compose_frames(paths, states, None, _ListWriter())  # type: ignore[arg-type]


def test_compose_frames_rejects_wrong_frame_size(tmp_path: Path) -> None:
    track, metrics, ctx = _context(320, 180)
    compositor = HudCompositor(layout_for("landscape"), ctx)
    states = make_frames(track, metrics, n_frames=3)
    paths = _jpeg_frames(tmp_path, 3, 640, 360)
    with pytest.raises(ValueError):
        compose_frames(paths, states, compositor, _ListWriter())  # type: ignore[arg-type]


def test_multi_worker_output_matches_single_worker(tmp_path: Path) -> None:
    width, height = 320, 180
    track, metrics, ctx = _context(width, height)
    compositor = HudCompositor(layout_for("landscape"), ctx)
    states = make_frames(track, metrics, n_frames=40)
    paths = _jpeg_frames(tmp_path, 40, width, height)

    serial = _ListWriter()
    compose_frames(paths, states, compositor, serial, workers=1)  # type: ignore[arg-type]
    parallel = _ListWriter()
    progress: list[tuple[int, int]] = []
    compose_frames(
        paths,
        states,
        compositor,
        parallel,  # type: ignore[arg-type]
        workers=4,
        on_progress=lambda done, total: progress.append((done, total)),
    )
    assert len(serial.frames) == len(parallel.frames) == 40
    for a, b in zip(serial.frames, parallel.frames, strict=True):
        assert np.array_equal(a, b)
    assert progress[-1] == (40, 40)
    assert [done for done, _ in progress] == list(range(1, 41))


def test_compose_frames_rejects_zero_workers(tmp_path: Path) -> None:
    width, height = 320, 180
    track, metrics, _ = _context(width, height)
    states = make_frames(track, metrics, n_frames=2)
    paths = _jpeg_frames(tmp_path, 2, width, height)
    with pytest.raises(ValueError):
        compose_frames(paths, states, None, _ListWriter(), workers=0)  # type: ignore[arg-type]


def test_composite_is_fast_at_full_hd() -> None:
    width, height = 1920, 1080
    track, metrics, ctx = _context(width, height)
    compositor = HudCompositor(layout_for("landscape"), ctx)
    states = make_frames(track, metrics, n_frames=20)
    frame = Image.new("RGB", (width, height), (90, 120, 150))
    compositor.composite(frame, states[0])  # warm-up: font loading and caches
    start = time.perf_counter()
    for state in states:
        compositor.composite(frame, state)
    mean_ms = (time.perf_counter() - start) / len(states) * 1000.0
    assert mean_ms < 60.0, f"mean composite time {mean_ms:.1f} ms"
