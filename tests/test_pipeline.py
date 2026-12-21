"""Tests for pipeline.py (WP-18) with the fake renderer: no browser, no network."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import make_metrics, make_track
from PIL import Image

from gpxflyover.camera.planner import path_heading
from gpxflyover.config import LightingConfig, load_config
from gpxflyover.frames import build_frame_states
from gpxflyover.models import FrameRenderSpec, Phase, RenderStats
from gpxflyover.pipeline import (
    PipelineError,
    Prepared,
    _camera_poses,
    _effective_lighting,
    _hold_ranges,
    _moving_mask,
    _solar_elevation_deg,
    lighting_utc,
    prepare,
    recompose,
    render,
    render_still,
)
from gpxflyover.render.fake import FakeRenderer, default_height_fn
from gpxflyover.timeline import build_timeline
from gpxflyover.video.encoder import probe_video
from gpxflyover.workdir import frame_path, read_manifest, run_paths, scene_hash

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "climb_loop.gpx"
STAGE_ORDER = ["prepare", "scene", "camera", "render", "repair", "compose"]


def _cfg(tmp_path: Path, **extra: object):
    overrides: dict = {
        "renderer": {"backend": "fake"},
        "video": {"duration_s": 4, "fps": 10},
        "labels": {"enabled": False},
        "work_dir": str(tmp_path / "work"),
    }
    for section, values in extra.items():
        overrides.setdefault(section, {}).update(values)  # type: ignore[union-attr]
    return load_config(presets=["draft"], overrides=overrides)


class CountingRenderer(FakeRenderer):
    """FakeRenderer that counts opens and renders, and can mark frames as having incomplete tiles.

    incomplete: frame index -> how many of its renders report tiles_loaded=False.
    fail_on: frame index whose render raises RuntimeError.
    """

    def __init__(
        self, width: int, height: int, *, incomplete: dict[int, int] | None = None, fail_on: int | None = None
    ):
        super().__init__(width, height)
        self.opens = 0
        self.rendered: list[int] = []
        self.incomplete_left = dict(incomplete or {})
        self.fail_on = fail_on

    def open(self) -> None:
        self.opens += 1
        super().open()

    def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
        if spec.index == self.fail_on:
            raise RuntimeError("boom")
        self.rendered.append(spec.index)
        stats = super().render_frame(spec, out_path)
        if self.incomplete_left.get(spec.index, 0) > 0:
            self.incomplete_left[spec.index] -= 1
            stats.tiles_loaded = False
        return stats


def _factory(renderer: CountingRenderer):
    def make(cfg, width, height, cache_dir):  # noqa: ARG001
        return renderer

    return make


def _photo_folder(folder: Path) -> Path:
    """One geotag-free JPEG taken at 10:06:00 +02:00, i.e. 08:06:00 UTC (track time 360 s)."""
    folder.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    exif[0x0112] = 1
    exif[0x8769] = {0x9003: "2026:06:01 10:06:00", 0x9011: "+02:00"}
    Image.new("RGB", (400, 200), "red").save(folder / "p.jpg", exif=exif)
    return folder


def _prepared_from_track(track, tz=None) -> Prepared:
    metrics = make_metrics(track)
    cfg = _cfg(Path("/unused"))  # only video/timeline defaults matter here
    timeline = build_timeline(track, metrics, cfg.video, cfg.timeline, [])
    frames = build_frame_states(track, metrics, timeline)
    return Prepared(track, metrics, [], [], tz, timeline, frames)


# ---------------------------------------------------------------- prepare
def test_prepare_without_photos_or_labels(tmp_path: Path) -> None:
    prepared = prepare(FIXTURE, _cfg(tmp_path))
    assert prepared.timeline.n_frames == 40
    assert prepared.photos == []
    assert prepared.labels == []
    assert len(prepared.frames) == 40
    assert all(p is Phase.MAIN for p in prepared.timeline.phase)


def test_prepare_places_photo_by_time_and_adds_holds(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, photos={"folder": str(_photo_folder(tmp_path / "photos"))})
    prepared = prepare(FIXTURE, cfg)
    assert len(prepared.photos) == 1
    assert prepared.photos[0].track_time_s == pytest.approx(360.0, abs=1.0)
    assert prepared.photos[0].match == "time"
    assert any(p is Phase.HOLD for p in prepared.timeline.phase)


def test_prepare_skips_unreadable_photo(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    folder = _photo_folder(tmp_path / "photos")
    (folder / "broken.jpg").write_bytes(b"not an image")
    cfg = _cfg(tmp_path, photos={"folder": str(folder)})
    with caplog.at_level("WARNING", logger="gpxflyover.pipeline"):
        prepared = prepare(FIXTURE, cfg)
    assert len(prepared.photos) <= 1
    assert any("broken.jpg" in r.message for r in caplog.records)


# ---------------------------------------------------------------- lighting
def test_lighting_utc_off_is_none() -> None:
    state = SimpleNamespace(utc=datetime(2026, 6, 1, 12, tzinfo=UTC))
    assert lighting_utc(state, LightingConfig(mode="off"), None, None) is None  # type: ignore[arg-type]


def test_lighting_utc_real_uses_frame_time() -> None:
    utc = datetime(2026, 6, 1, 12, tzinfo=UTC)
    state = SimpleNamespace(utc=utc)
    assert lighting_utc(state, LightingConfig(mode="real"), None, None) == utc  # type: ignore[arg-type]


def test_lighting_utc_fixed_uses_local_time_in_zone() -> None:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Zurich")
    start = datetime(2026, 12, 18, 8, 53, 46, tzinfo=UTC)
    cfg = LightingConfig(mode="fixed", fixed_local_time="11:00")
    got = lighting_utc(SimpleNamespace(utc=None), cfg, tz, start)  # type: ignore[arg-type]
    assert got == datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)


def test_lighting_real_without_frame_time_falls_back_to_fixed() -> None:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Europe/Zurich")
    start = datetime(2026, 12, 18, 8, 53, 46, tzinfo=UTC)
    cfg = LightingConfig(mode="real", fixed_local_time="11:00")
    got = lighting_utc(SimpleNamespace(utc=None), cfg, tz, start)  # type: ignore[arg-type]
    assert got == datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)


def test_solar_elevation_reference_values() -> None:
    lat, lon = 47.37, 8.45
    summer = _solar_elevation_deg(datetime(2026, 6, 21, 11, 28, tzinfo=UTC), lat, lon)
    winter = _solar_elevation_deg(datetime(2026, 12, 18, 9, 0, tzinfo=UTC), lat, lon)
    night = _solar_elevation_deg(datetime(2026, 12, 18, 22, 0, tzinfo=UTC), lat, lon)
    assert abs(summer - 66) < 1.5
    assert abs(winter - 12) < 1.5
    assert night < 0


def test_effective_lighting_switches_dark_track_to_fixed() -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=47.37, lon0=8.45)
    track.start_time = datetime(2026, 12, 18, 22, 0, tzinfo=UTC)
    prepared = _prepared_from_track(track)
    cfg = LightingConfig(mode="real", fixed_local_time="11:00")
    effective = _effective_lighting(cfg, prepared)
    assert effective.mode == "fixed"
    assert cfg.mode == "real"  # the original is untouched


def test_effective_lighting_keeps_daylight_track_real() -> None:
    track = make_track(n=601, dt=1.0, speed=3.0, lat0=47.37, lon0=8.45)
    track.start_time = datetime(2026, 6, 21, 10, 0, tzinfo=UTC)
    prepared = _prepared_from_track(track)
    assert _effective_lighting(LightingConfig(mode="real"), prepared).mode == "real"


# ---------------------------------------------------------------- camera helpers
def test_hold_ranges_are_maximal_runs() -> None:
    phases = [Phase.MAIN, Phase.HOLD, Phase.HOLD, Phase.MAIN, Phase.HOLD]
    timeline = SimpleNamespace(phase=phases)
    assert _hold_ranges(timeline) == [(1, 3), (4, 5)]  # type: ignore[arg-type]


def test_moving_mask_keeps_heading_during_pause() -> None:
    track = make_track(n=121, dt=1.0, speed=3.0, pause=(40, 80))
    metrics = make_metrics(track)
    cfg = _cfg(Path("/x"), timeline={"compress_pauses": False})  # keep the pause long enough to sample
    timeline = build_timeline(track, metrics, cfg.video, cfg.timeline, [])
    frames = build_frame_states(track, metrics, timeline)

    mask = _moving_mask(frames)
    assert mask.dtype == bool
    assert mask.any() and not mask.all()
    lat = np.array([s.lat for s in frames])
    lon = np.array([s.lon for s in frames])
    with_mask = path_heading(lat, lon, cfg.video.fps, cfg.camera, moving=mask)
    assert np.all(np.isfinite(with_mask))


# ---------------------------------------------------------------- render end to end
def test_render_end_to_end(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "out" / "flyover.mp4"
    stages: list[str] = []
    result = render(
        FIXTURE,
        out,
        cfg,
        renderer_factory=_factory(CountingRenderer(640, 360)),
        on_progress=lambda stage, done, total: stages.append(stage),
    )
    assert result == out and out.is_file()
    info = probe_video(out)
    assert (info["width"], info["height"]) == (640, 360)
    assert round(info["fps"]) == 10
    assert int(round(info["n_frames"])) == 40

    prepared = prepare(FIXTURE, cfg, fetch_labels=False)
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    manifest = read_manifest(paths)
    assert manifest["status"] == "encoded"
    assert manifest["outputs"] == [str(out)]
    assert prepared.timeline.n_frames == 40
    camera = json.loads(paths.camera_path.read_text(encoding="utf-8"))
    assert len(camera["poses"]) == 40

    seen = list(dict.fromkeys(stages))
    assert seen == [s for s in STAGE_ORDER if s in seen]
    assert "repair" not in stages


def test_resume_renders_nothing_and_opens_no_renderer(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))

    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert renderer.opens == 0
    assert renderer.rendered == []


def test_resume_renders_only_deleted_frames(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    deleted = [2, 7, 11, 23, 39]
    for i in deleted:
        frame_path(paths, i).unlink()

    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert sorted(renderer.rendered) == deleted


def test_resume_false_renders_all_frames(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer), resume=False)
    assert sorted(renderer.rendered) == list(range(40))


def test_repair_rerenders_incomplete_frame_once(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    renderer = CountingRenderer(640, 360, incomplete={3: 1})
    stages: list[str] = []
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer), on_progress=lambda s, d, t: stages.append(s))
    assert renderer.rendered.count(3) == 2
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["incomplete_frames"] == []
    assert "repair" in stages


def test_repair_always_incomplete_is_kept_and_retried_on_resume(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    renderer = CountingRenderer(640, 360, incomplete={3: 10**6})
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["incomplete_frames"] == [3]

    again = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(again))
    assert 3 in again.rendered


def test_photo_run_contains_orbit_over_holds(tmp_path: Path) -> None:
    folder = _photo_folder(tmp_path / "photos")
    cfg = _cfg(tmp_path, video={"duration_s": 20}, photos={"folder": str(folder)})
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg, [folder / "p.jpg"]))
    camera = json.loads(paths.camera_path.read_text(encoding="utf-8"))
    orbit = [s for s in camera["shots"] if s["type"] == "orbit"]
    assert orbit
    prepared = prepare(FIXTURE, cfg, fetch_labels=False)
    holds = [i for i, p in enumerate(prepared.timeline.phase) if p is Phase.HOLD]
    assert holds
    for i in holds:
        assert any(s["start_frame"] <= i < s["end_frame"] for s in orbit)


def test_clean_frames_removes_frame_directory(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)), clean_frames=True)
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert not paths.frames_dir.exists()


def test_renderer_failure_keeps_earlier_frames_and_resumes(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    with pytest.raises(PipelineError, match="frame 10"):
        render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360, fail_on=10)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert all(frame_path(paths, i).is_file() for i in range(10))
    assert not frame_path(paths, 10).exists()

    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert sorted(renderer.rendered) == list(range(10, 40))


def test_keyboard_interrupt_is_not_wrapped(tmp_path: Path) -> None:
    class Interrupting(CountingRenderer):
        def render_frame(self, spec, out_path):  # type: ignore[override]
            if spec.index == 5:
                raise KeyboardInterrupt
            return super().render_frame(spec, out_path)

    cfg = _cfg(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        render(FIXTURE, tmp_path / "x.mp4", cfg, renderer_factory=_factory(Interrupting(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["status"] == "rendering"


# ---------------------------------------------------------------- recompose
def test_recompose_with_imperial_hud_needs_no_renderer(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    render(FIXTURE, tmp_path / "a.mp4", cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))

    imperial = _cfg(tmp_path, hud={"units": "imperial"})
    out = recompose(paths.root, tmp_path / "b.mp4", imperial)
    assert out.is_file()
    assert int(round(probe_video(out)["n_frames"])) == 40


def test_recompose_rejects_scene_changes(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    render(FIXTURE, tmp_path / "a.mp4", cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    with pytest.raises(PipelineError, match="camera"):
        recompose(paths.root, tmp_path / "b.mp4", _cfg(tmp_path, camera={"seed": 3}))


def test_recompose_rejects_random_folder(tmp_path: Path) -> None:
    folder = tmp_path / "random"
    folder.mkdir()
    (folder / "notes.txt").write_text("hi")
    with pytest.raises(PipelineError, match="not a gpxflyover run directory"):
        recompose(folder, tmp_path / "out.mp4")


# ---------------------------------------------------------------- still
def test_render_still_writes_png(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = render_still(FIXTURE, tmp_path / "still.png", cfg, 0.5, renderer_factory=_factory(CountingRenderer(640, 360)))
    with Image.open(out) as im:
        assert im.size == (640, 360)
    assert not (tmp_path / "work").exists()  # touches no run directory


def test_render_still_rejects_fraction_out_of_range(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        render_still(FIXTURE, tmp_path / "still.png", _cfg(tmp_path), 1.5)


# ---------------------------------------------------------------- camera plan
def test_camera_plan_has_no_nan_and_clears_terrain(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    prepared = prepare(FIXTURE, cfg, fetch_labels=False)
    renderer = FakeRenderer(640, 360)
    poses = _camera_poses(None, prepared, renderer, cfg, 640, 360, "", False)
    assert len(poses) == prepared.timeline.n_frames
    heights = np.array([p.height_m for p in poses])
    lat = np.array([p.lat for p in poses])
    lon = np.array([p.lon for p in poses])
    assert np.all(np.isfinite(heights))
    assert np.all(heights - default_height_fn(lat, lon) >= cfg.camera.min_clearance_m - 0.5)


def test_camera_plan_reports_progress(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    prepared = prepare(FIXTURE, cfg, fetch_labels=False)
    seen: list[tuple[str, int, int]] = []
    _camera_poses(None, prepared, FakeRenderer(640, 360), cfg, 640, 360, "", False, lambda *a: seen.append(a))
    assert seen == [("camera", 0, 1), ("camera", 1, 1)]


# ---------------------------------------------------------------- slow demo
@pytest.mark.slow
def test_demo_prepare_and_camera_plan(demo_gpx: Path) -> None:
    from gpxflyover.config import AppConfig

    cfg = AppConfig()
    prepared = prepare(demo_gpx, cfg, fetch_labels=False)
    assert prepared.timeline.n_frames == 1800
    poses = _camera_poses(None, prepared, FakeRenderer(1920, 1080), cfg, 1920, 1080, "", False)
    heights = np.array([p.height_m for p in poses])
    lat = np.array([p.lat for p in poses])
    lon = np.array([p.lon for p in poses])
    assert np.all(np.isfinite(heights))
    assert np.all(heights - default_height_fn(lat, lon) >= cfg.camera.min_clearance_m - 0.5)
