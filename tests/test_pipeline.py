"""Tests for pipeline.py (WP-18) with the fake renderer: no browser, no network."""

from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from conftest import make_metrics, make_track
from PIL import Image

import gpxflyover.pipeline as pipeline_mod
from gpxflyover.camera.planner import path_heading
from gpxflyover.config import LightingConfig, load_config
from gpxflyover.frames import build_frame_states
from gpxflyover.geo import haversine_m
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.models import FrameRenderSpec, Phase, Photo, PlaceLabel, RenderStats
from gpxflyover.pipeline import (
    _SIDE_OFFSETS_M,
    PipelineError,
    Prepared,
    _camera_poses,
    _canopy_smoothed,
    _effective_lighting,
    _flight_heights,
    _hold_ranges,
    _local_percentile,
    _moving_mask,
    _side_points,
    _solar_elevation_deg,
    build_scene,
    lighting_utc,
    prepare,
    recompose,
    render,
    render_still,
)
from gpxflyover.render.fake import FakeRenderer, default_height_fn
from gpxflyover.timeline import build_timeline
from gpxflyover.video.encoder import EncoderError, VideoEncoder, probe_video
from gpxflyover.workdir import frame_path, read_manifest, run_paths, scene_hash, write_manifest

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
    moved: frame index -> how many of its renders report camera_moved=True.
    fail_on: frame index whose render raises RuntimeError.
    """

    def __init__(
        self,
        width: int,
        height: int,
        *,
        incomplete: dict[int, int] | None = None,
        moved: dict[int, int] | None = None,
        fail_on: int | None = None,
    ):
        super().__init__(width, height)
        self.opens = 0
        self.rendered: list[int] = []
        self.incomplete_left = dict(incomplete or {})
        self.moved_left = dict(moved or {})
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
        if self.moved_left.get(spec.index, 0) > 0:
            self.moved_left[spec.index] -= 1
            stats.camera_moved = True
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


def test_repair_rerenders_frame_whose_camera_moved(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    renderer = CountingRenderer(640, 360, moved={5: 1})
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert renderer.rendered.count(5) == 2
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["incomplete_frames"] == []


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


# ---------------------------------------------------------------- place labels vs. resumed frames (WP-20d)
EMPTY_LABELS_DIGEST = hashlib.sha256(b"[]").hexdigest()


def _labels_near_track() -> list[PlaceLabel]:
    points = read_gpx(FIXTURE).points
    start, end = points[0], points[len(points) // 2]  # the loop returns to its start
    return [
        PlaceLabel("Alpha Peak", "peak", float(start.lat), float(start.lon), 1000.0, 2.0),
        PlaceLabel("Beta Col", "saddle", float(end.lat), float(end.lon), None, 1.0),
    ]


def _label_store(monkeypatch: pytest.MonkeyPatch, labels: list[PlaceLabel]) -> list[int]:
    """Replace the Overpass fetch; the list is read at each call, so tests can change it between renders.

    Returns the call log: one entry per fetch call.
    """
    calls: list[int] = []

    def fake_fetch(area, kinds, overpass_url, cache_dir):  # noqa: ARG001
        calls.append(len(labels))
        return list(labels)

    monkeypatch.setattr(pipeline_mod, "fetch_osm_labels", fake_fetch)
    return calls


class SceneRecordingRenderer(CountingRenderer):
    """CountingRenderer that keeps the label names of the scene it was given."""

    def __init__(self, width: int, height: int):
        super().__init__(width, height)
        self.scene_labels: list[str] | None = None

    def load_scene(self, scene) -> None:
        self.scene_labels = [lab.name for lab in scene.labels]
        super().load_scene(scene)


def test_labels_change_rerenders_all_frames(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path, labels={"enabled": True})
    out = tmp_path / "flyover.mp4"
    labels: list[PlaceLabel] = []
    _label_store(monkeypatch, labels)

    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["labels_count"] == 0
    assert read_manifest(paths)["labels_digest"] == EMPTY_LABELS_DIGEST
    camera_before = json.loads(paths.camera_path.read_text(encoding="utf-8"))

    labels[:] = _labels_near_track()
    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert sorted(renderer.rendered) == list(range(40))
    manifest = read_manifest(paths)
    assert manifest["labels_count"] == 2
    assert manifest["status"] == "encoded"
    assert json.loads(paths.camera_path.read_text(encoding="utf-8")) == camera_before

    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert renderer.opens == 0
    assert renderer.rendered == []


def test_manifest_without_labels_digest_is_not_rerendered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path, labels={"enabled": True})
    out = tmp_path / "flyover.mp4"
    labels: list[PlaceLabel] = []
    _label_store(monkeypatch, labels)
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    manifest = read_manifest(paths)
    del manifest["labels_digest"]
    write_manifest(paths, manifest)

    labels[:] = _labels_near_track()
    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert renderer.opens == 0
    assert renderer.rendered == []


def test_labels_disabled_records_empty_digest_and_reruns_open_no_renderer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path)  # labels disabled by the helper
    out = tmp_path / "flyover.mp4"

    def must_not_fetch(*args, **kwargs):  # noqa: ARG001
        raise AssertionError("labels disabled: Overpass must not be queried")

    monkeypatch.setattr(pipeline_mod, "fetch_osm_labels", must_not_fetch)
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    manifest = read_manifest(paths)
    assert manifest["labels_digest"] == EMPTY_LABELS_DIGEST
    assert manifest["labels_count"] == 0

    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert renderer.opens == 0
    assert renderer.rendered == []


def test_labelled_run_rerun_without_overpass_fetches_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path, labels={"enabled": True})
    out = tmp_path / "flyover.mp4"
    labels = _labels_near_track()
    _label_store(monkeypatch, labels)
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))

    labels.clear()  # Overpass now answers with nothing
    calls = _label_store(monkeypatch, labels)
    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert calls == []
    assert renderer.opens == 0
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["labels_count"] == 2


def test_interrupted_labelled_run_resumes_with_stored_labels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path, labels={"enabled": True})
    out = tmp_path / "flyover.mp4"
    labels = _labels_near_track()
    _label_store(monkeypatch, labels)
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    deleted = [2, 7, 11]
    for i in deleted:
        frame_path(paths, i).unlink()

    labels.clear()
    calls = _label_store(monkeypatch, labels)
    renderer = SceneRecordingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert calls == []
    assert sorted(renderer.rendered) == deleted
    assert renderer.scene_labels == ["Alpha Peak", "Beta Col"]


def test_empty_first_fetch_then_labels_rerenders_and_stores_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _cfg(tmp_path, labels={"enabled": True})
    out = tmp_path / "flyover.mp4"
    labels: list[PlaceLabel] = []
    _label_store(monkeypatch, labels)
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))

    labels[:] = _labels_near_track()
    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer))
    assert sorted(renderer.rendered) == list(range(40))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    stored = json.loads((paths.root / "labels.json").read_text(encoding="utf-8"))
    assert [row["name"] for row in stored] == ["Alpha Peak", "Beta Col"]
    assert read_manifest(paths)["labels_count"] == 2


def test_resume_false_deletes_labels_and_fetches_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _cfg(tmp_path, labels={"enabled": True})
    out = tmp_path / "flyover.mp4"
    labels = _labels_near_track()
    _label_store(monkeypatch, labels)
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))

    labels.clear()
    calls = _label_store(monkeypatch, labels)
    renderer = CountingRenderer(640, 360)
    render(FIXTURE, out, cfg, renderer_factory=_factory(renderer), resume=False)
    assert calls == [0]
    assert sorted(renderer.rendered) == list(range(40))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert json.loads((paths.root / "labels.json").read_text(encoding="utf-8")) == []
    assert read_manifest(paths)["labels_count"] == 0


# ---------------------------------------------------------------- google3d canopy smoothing (WP-20d fix-up)
def _along_m(track) -> np.ndarray:
    step = haversine_m(track.lat[:-1], track.lon[:-1], track.lat[1:], track.lon[1:])
    return np.concatenate(([0.0], np.cumsum(step)))


def _canopy_profile(track) -> np.ndarray:
    """Ground at 500 m; between 100 and 400 m every other point is a tree crown at 525 m."""
    along = _along_m(track)
    heights = np.full(track.lat.size, 500.0)
    canopy = (along >= 100.0) & (along <= 400.0)
    heights[canopy & (np.arange(heights.size) % 2 == 0)] = 525.0
    return heights


def test_canopy_smoothing_fills_gaps_and_keeps_ground() -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)  # 600 m straight, a point every 5 m
    along = _along_m(track)
    assert along[-1] == pytest.approx(600.0, rel=1e-3)
    out = _canopy_smoothed(_canopy_profile(track), track.lat, track.lon, track.segment)

    canopy = np.flatnonzero((along >= 150.0) & (along <= 350.0))
    assert np.all(np.abs(out[canopy] - 525.0) < 1.0)
    assert np.all(np.abs(np.diff(out[canopy])) < 1.0)
    ground = (along <= 60.0) | (along >= 460.0)
    assert np.all(np.abs(out[ground] - 500.0) < 1.0)
    assert out.min() >= 499.5


def test_build_scene_smooths_only_for_google3d(tmp_path: Path) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    profile = _canopy_profile(track)
    prepared = _prepared_from_track(track)

    class ProfileRenderer(FakeRenderer):
        def sample_heights(self, lat, lon):  # noqa: ARG002
            return profile.copy()

    renderer = ProfileRenderer(640, 360)
    cfg = _cfg(tmp_path, renderer={"provider": "google3d"})
    offset = cfg.renderer.track_offset_m
    scene = build_scene(prepared, renderer, cfg)
    smoothed = _canopy_smoothed(profile, track.lat, track.lon, track.segment)
    np.testing.assert_allclose(scene.height_m, smoothed + offset)
    assert np.max(np.abs(scene.height_m - offset - profile)) > 5.0  # the canopy was actually smoothed

    cfg_sw = _cfg(tmp_path, renderer={"provider": "swisstopo"})
    scene_sw = build_scene(prepared, renderer, cfg_sw)
    np.testing.assert_allclose(scene_sw.height_m, profile + cfg_sw.renderer.track_offset_m)


def test_canopy_smoothing_keeps_segments_independent() -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    track.segment[60:] = 1
    heights = np.full(121, 500.0)
    heights[:60] = 525.0  # segment 0 is a canopy plateau, segment 1 is bare ground
    out = _canopy_smoothed(heights, track.lat, track.lon, track.segment)
    np.testing.assert_allclose(out[:60], 525.0, atol=1e-9)
    np.testing.assert_allclose(out[60:], 500.0, atol=1e-9)


def test_canopy_smoothing_keeps_nan_and_does_not_spread_it() -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    heights = _canopy_profile(track)
    heights[[30, 31]] = np.nan
    out = _canopy_smoothed(heights, track.lat, track.lon, track.segment)
    assert np.isnan(out[[30, 31]]).all()
    others = np.setdiff1d(np.arange(out.size), [30, 31])
    assert np.isfinite(out[others]).all()
    assert np.all((out[others] >= 499.5) & (out[others] <= 525.5))


# ---------------------------------------------------------------- google3d: the line follows the bare ground
GEOID_M = 47.0  # the photo mesh (ellipsoidal heights) lies this far above swisstopo's terrain (about sea level)
M_PER_DEG = 111_195.0


def _strip(track, start_m: float, end_m: float, half_width_m: float = 30.0, crown_m: float = 22.0):
    """Tree crowns crown_m high within half_width_m of an eastbound track, from start_m to end_m along it."""
    lat0, lon0 = float(track.lat[0]), float(track.lon[0])

    def crowns(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        north = (np.asarray(lat) - lat0) * M_PER_DEG
        east = (np.asarray(lon) - lon0) * M_PER_DEG * math.cos(math.radians(lat0))
        inside = (np.abs(north) < half_width_m) & (east >= start_m) & (east <= end_m)
        return np.where(inside, crown_m, 0.0)

    return crowns


class MeshRenderer(FakeRenderer):
    """google3d stand-in: the photo mesh is a sloping ground plus tree crowns. models maps the ground sources that
    answer to how far below the mesh's frame each model's frame lies at (lat, lon)."""

    def __init__(self, track, crowns, models) -> None:
        super().__init__(640, 360)
        self.lat0, self.lon0 = float(track.lat[0]), float(track.lon[0])
        self.crowns = crowns
        self.models = models
        self.ground_calls: list[tuple[str, int]] = []

    def ground(self, lat, lon) -> np.ndarray:
        return 500.0 + 2000.0 * (np.asarray(lat) - self.lat0) + 1000.0 * (np.asarray(lon) - self.lon0)

    def sample_heights(self, lat, lon):
        return self.ground(lat, lon) + self.crowns(lat, lon)

    def sample_ground_heights(self, lat, lon, source):
        self.ground_calls.append((source, len(lat)))
        if source not in self.models:
            return None
        return self.ground(lat, lon) - self.models[source](np.asarray(lat), np.asarray(lon))


def _swisstopo_frame(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:  # noqa: ARG001
    return np.full(np.shape(lat), GEOID_M)


def _line_m(tmp_path: Path, track, renderer, **extra: object) -> np.ndarray:
    cfg = _cfg(tmp_path, renderer={"provider": "google3d"}, **extra)
    return build_scene(_prepared_from_track(track), renderer, cfg).height_m - cfg.renderer.track_offset_m


def test_google3d_line_runs_on_the_ground_under_trees(tmp_path: Path) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)  # 600 m east, inside Switzerland
    crowns = _strip(track, 100.0, 400.0)
    renderer = MeshRenderer(track, crowns, {"swisstopo": _swisstopo_frame})
    line = _line_m(tmp_path, track, renderer)
    ground = renderer.ground(track.lat, track.lon)
    under = crowns(track.lat, track.lon) > 0.0
    assert under.any() and (~under).any()
    np.testing.assert_allclose(line[~under], ground[~under], atol=1e-6)  # open ground: the mesh itself
    np.testing.assert_allclose(line[under], ground[under] + 1.0, atol=1e-6)  # 1 m above the forest floor
    assert {source for source, _ in renderer.ground_calls} == {"swisstopo"}


def test_google3d_offset_comes_from_beside_a_track_that_is_all_under_trees(tmp_path: Path) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    renderer = MeshRenderer(track, _strip(track, -10.0, 700.0), {"swisstopo": _swisstopo_frame})
    line = _line_m(tmp_path, track, renderer)
    np.testing.assert_allclose(line, renderer.ground(track.lat, track.lon) + 1.0, atol=1e-6)


def test_google3d_outside_switzerland_uses_world_terrain_with_a_local_offset(tmp_path: Path) -> None:
    track = make_track(n=301, dt=1.0, speed=5.0, heading_deg=90.0, lat0=48.5, lon0=9.0)  # 1.5 km, Germany
    crowns = _strip(track, 300.0, 700.0)  # a forest longer than the 300 m window

    def world_frame(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:  # noqa: ARG001
        east = (lon - track.lon[0]) * M_PER_DEG * math.cos(math.radians(48.5))
        return -4.0 + 2.0 * np.sin(2.0 * np.pi * east / 3000.0)  # World Terrain's error changes slowly

    renderer = MeshRenderer(track, crowns, {"swisstopo": _swisstopo_frame, "world": world_frame})
    line = _line_m(tmp_path, track, renderer)
    ground = renderer.ground(track.lat, track.lon)
    under = crowns(track.lat, track.lon) > 0.0
    assert np.all(np.abs(line[~under] - ground[~under]) < 1.0)
    assert np.all(np.abs(line[under] - ground[under] - 1.0) < 1.0)
    assert {source for source, _ in renderer.ground_calls} == {"world"}  # swisstopo has no data there


def test_google3d_falls_back_to_world_terrain_without_swisstopo(tmp_path: Path) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    crowns = _strip(track, 100.0, 400.0)
    renderer = MeshRenderer(track, crowns, {"world": lambda lat, lon: np.full(np.shape(lat), -3.0)})  # noqa: ARG005
    line = _line_m(tmp_path, track, renderer)
    np.testing.assert_allclose(
        line, renderer.ground(track.lat, track.lon) + np.where(crowns(track.lat, track.lon) > 0, 1.0, 0.0), atol=1e-6
    )
    assert [source for source, _ in renderer.ground_calls][:2] == ["swisstopo", "world"]


def test_google3d_without_a_ground_model_warns_and_smooths_the_canopy(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    renderer = MeshRenderer(track, _strip(track, 100.0, 400.0), {})
    with caplog.at_level(logging.WARNING, logger="gpxflyover.pipeline"):
        line = _line_m(tmp_path, track, renderer)
    surface = renderer.sample_heights(track.lat, track.lon)
    np.testing.assert_allclose(line, _canopy_smoothed(surface, track.lat, track.lon, track.segment))
    assert "no bare-ground heights" in caplog.text


def test_terrain_providers_need_no_ground_model(tmp_path: Path) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    renderer = MeshRenderer(track, _strip(track, 100.0, 400.0), {"swisstopo": _swisstopo_frame})
    cfg = _cfg(tmp_path, renderer={"provider": "swisstopo"})
    scene = build_scene(_prepared_from_track(track), renderer, cfg)
    surface = renderer.sample_heights(track.lat, track.lon)
    np.testing.assert_allclose(scene.height_m, surface + cfg.renderer.track_offset_m)
    assert renderer.ground_calls == []
    assert FakeRenderer(64, 64).sample_ground_heights(track.lat, track.lon, "swisstopo") is None


def test_side_points_lie_across_the_direction_of_travel() -> None:
    track = make_track(n=123, dt=1.0, speed=5.0, heading_deg=90.0)  # 610 m east, a point every 5 m
    lat, lon, along = _side_points(track.lat, track.lon)
    rows = along.reshape(len(_SIDE_OFFSETS_M), -1)
    assert np.all(rows == rows[0])
    np.testing.assert_allclose(rows[0], [5.0, 150.0, 300.0, 450.0, 600.0], atol=0.01)  # every 150 m, from point 1
    cum = _along_m(track)
    st_lat, st_lon = np.interp(along, cum, track.lat), np.interp(along, cum, track.lon)
    offsets = np.repeat(np.array(_SIDE_OFFSETS_M), rows.shape[1])
    np.testing.assert_allclose(haversine_m(st_lat, st_lon, lat, lon), np.abs(offsets), atol=0.5)
    assert np.array_equal(lat > st_lat, offsets < 0.0)  # negative offsets: left of an eastbound track, north


def test_side_points_of_a_track_that_does_not_move() -> None:
    track = make_track(n=5, speed=0.0)
    assert all(a.size == 0 for a in _side_points(track.lat, track.lon))


def test_local_percentile_follows_a_slow_drift_below_the_crowns() -> None:
    along = np.arange(0.0, 3000.0, 10.0)
    drift = 2.0 * np.sin(2.0 * np.pi * along / 3000.0)
    values = drift + np.where((along // 50.0) % 2 == 0, 20.0, 0.0)  # tree crowns on every other 50 m
    np.testing.assert_allclose(_local_percentile(along, values, along, 300.0, 10.0), drift, atol=1.0)


def test_local_percentile_takes_points_beside_the_track_and_skips_nan() -> None:
    along = np.arange(0.0, 1000.0, 10.0)
    on_track = np.full(along.size, 22.0)  # all under trees
    on_track[::7] = np.nan
    side_at = np.repeat(np.arange(0.0, 1000.0, 150.0), 4)[::-1]  # any order
    at = np.concatenate([along, side_at])
    values = np.concatenate([on_track, np.zeros(side_at.size)])
    np.testing.assert_allclose(_local_percentile(at, values, along, 300.0, 10.0), 0.0, atol=1e-9)
    assert np.all(_local_percentile(along, np.full(along.size, np.nan), along, 300.0, 10.0) == 0.0)


# ---------------------------------------------------------------- track_style.altitude "gps" (flights)
def test_flight_heights_line_gps_altitude_up_with_the_ground_at_take_off_and_landing() -> None:
    t = np.arange(0.0, 601.0)
    ground = 800.0 + 0.1 * t
    above = np.where((t > 60.0) & (t < 540.0), 1000.0 * np.sin(np.pi * (t - 60.0) / 480.0) ** 2, 0.0)
    drift = 6.0 * t / 600.0  # the altimeter drifts 6 m during the flight
    ele = ground - GEOID_M + above + drift
    np.testing.assert_allclose(_flight_heights(ele, t, ground), ground + above, atol=0.15)


def test_flight_heights_never_go_below_the_ground() -> None:
    t = np.arange(0.0, 301.0)
    ground = np.full(t.size, 500.0)
    ele = 500.0 + np.where((t > 100.0) & (t < 200.0), -30.0, 0.0)  # a 30 m altimeter dip mid-flight
    out = _flight_heights(ele, t, ground)
    assert np.all(out >= ground)
    np.testing.assert_allclose(out, ground)


def test_flight_heights_of_a_short_track_use_one_offset() -> None:
    t = np.arange(0.0, 11.0)
    ground = np.full(t.size, 500.0)
    out = _flight_heights(ground - 40.0 + t, t, ground)  # both 20 s windows hold the whole track: offset 35 m
    np.testing.assert_allclose(out, np.fmax(ground + t - 5.0, ground), atol=1e-9)


def test_flight_heights_need_gps_altitudes() -> None:
    t = np.arange(0.0, 11.0)
    assert _flight_heights(np.full(t.size, np.nan), t, np.zeros(t.size)) is None


class FlatRenderer(FakeRenderer):
    def sample_heights(self, lat, lon):  # noqa: ARG002
        return np.full(np.shape(lat), 300.0)


def test_build_scene_gps_altitude_flies_above_the_ground(tmp_path: Path) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    above = 200.0 * np.sin(np.pi * np.clip((track.t - 30.0) / 60.0, 0.0, 1.0)) ** 2  # on the ground first and last
    track.ele[:] = 290.0 + above  # the GPS altitude reads 10 m low
    prepared = _prepared_from_track(track)
    cfg = _cfg(tmp_path, track_style={"altitude": "gps"})
    scene = build_scene(prepared, FlatRenderer(640, 360), cfg)
    np.testing.assert_allclose(scene.height_m, 300.0 + above + cfg.renderer.track_offset_m, atol=1e-6)
    ground = build_scene(prepared, FlatRenderer(640, 360), _cfg(tmp_path))
    np.testing.assert_allclose(ground.height_m, 300.0 + cfg.renderer.track_offset_m)


def test_build_scene_gps_altitude_without_altitudes_follows_the_ground(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    track = make_track(n=121, dt=1.0, speed=5.0, heading_deg=90.0)
    track.ele[:] = np.nan
    cfg = _cfg(tmp_path, track_style={"altitude": "gps"})
    with caplog.at_level(logging.WARNING, logger="gpxflyover.pipeline"):
        scene = build_scene(_prepared_from_track(track), FlatRenderer(640, 360), cfg)
    np.testing.assert_allclose(scene.height_m, 300.0 + cfg.renderer.track_offset_m)
    assert "no altitudes" in caplog.text


def test_render_with_gps_altitude_draws_the_marker_at_the_flight_heights(tmp_path: Path) -> None:
    class SpecRenderer(CountingRenderer):
        def __init__(self) -> None:
            super().__init__(640, 360)
            self.specs: dict[int, FrameRenderSpec] = {}

        def render_frame(self, spec: FrameRenderSpec, out_path: Path) -> RenderStats:
            self.specs[spec.index] = spec
            return super().render_frame(spec, out_path)

    cfg = _cfg(tmp_path, track_style={"altitude": "gps"})
    renderer = SpecRenderer()
    out = render(FIXTURE, tmp_path / "flight.mp4", cfg, renderer_factory=_factory(renderer))
    assert out.is_file()
    prepared = prepare(FIXTURE, cfg, fetch_labels=False)
    track = prepared.track
    flight = _flight_heights(track.ele, track.t, renderer.sample_heights(track.lat, track.lon))
    assert flight is not None
    expected = np.interp(prepared.timeline.track_time_s, track.t, flight + cfg.renderer.track_offset_m)
    got = np.array([renderer.specs[i].marker_height_m for i in range(prepared.timeline.n_frames)])
    np.testing.assert_allclose(got, expected, atol=1e-6)


def test_camera_aims_at_the_athlete_height_when_given(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path, camera={"mode": "chase"})
    prepared = prepare(FIXTURE, cfg)
    renderer = FakeRenderer(640, 360)
    on_ground = _camera_poses(None, prepared, renderer, cfg, 640, 360, "", False)
    n = prepared.timeline.n_frames
    flying = _camera_poses(None, prepared, renderer, cfg, 640, 360, "", False, None, np.full(n, 5000.0))
    assert max(p.height_m for p in on_ground) < 5000.0 < min(p.height_m for p in flying)


# ---------------------------------------------------------------- skipped photos are reported (WP-20d fix-up)
def _matched_photos(track_times_s: list[float]) -> list[Photo]:
    return [
        Photo(
            path=Path(f"photo{i}.jpg"),
            taken_utc=None,
            lat=None,
            lon=None,
            track_time_s=t,
            point_index=0,
            match="time",
            width=400,
            height=200,
        )
        for i, t in enumerate(track_times_s)
    ]


def _prepare_with_matched_photos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, times_fraction: list[float], duration_s: float
) -> Prepared:
    track_total = float(prepare(FIXTURE, _cfg(tmp_path)).track.t[-1])
    monkeypatch.setattr(pipeline_mod, "find_photos", lambda folder: [Path(f"photo{i}.jpg") for i in range(3)])
    monkeypatch.setattr(pipeline_mod, "read_photo_meta", lambda path: None)
    monkeypatch.setattr(
        pipeline_mod,
        "match_photos",
        lambda metas, track, tz, pcfg: _matched_photos([f * track_total for f in times_fraction]),
    )
    folder = tmp_path / "photos"
    folder.mkdir(exist_ok=True)
    cfg = _cfg(tmp_path, video={"duration_s": duration_s}, photos={"folder": str(folder), "hold_s": 0.0})
    return prepare(FIXTURE, cfg)


def test_prepare_logs_skipped_photos_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # min gap = 6 s of a 20 s video = 0.3 of the track; the middle photo is 0.1 after the first one
    with caplog.at_level("INFO", logger="gpxflyover.pipeline"):
        prepared = _prepare_with_matched_photos(tmp_path, monkeypatch, [0.2, 0.3, 0.8], duration_s=20.0)
    assert len(prepared.photos) == 2
    records = [r for r in caplog.records if "photos skipped" in r.getMessage()]
    assert len(records) == 1
    assert "1 of 3 photos skipped" in records[0].getMessage()


def test_prepare_logs_nothing_when_all_photos_fit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO", logger="gpxflyover.pipeline"):
        prepared = _prepare_with_matched_photos(tmp_path, monkeypatch, [0.2, 0.3, 0.8], duration_s=600.0)
    assert len(prepared.photos) == 3
    assert not [r for r in caplog.records if "photos skipped" in r.getMessage()]


# ---------------------------------------------------------------- encoding
def test_output_type_that_cannot_hold_the_codec_fails_before_rendering(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)  # h264, which WebM cannot hold
    renderer = CountingRenderer(640, 360)
    with pytest.raises(PipelineError, match="webm"):
        render(FIXTURE, tmp_path / "flyover.webm", cfg, renderer_factory=_factory(renderer))
    assert renderer.rendered == []
    assert not cfg.work_dir.exists() or not any(cfg.work_dir.iterdir())


def test_manifest_records_the_encoder(tmp_path: Path) -> None:
    cfg = _cfg(tmp_path)
    cfg.video.encoder = "software"
    cfg.video.crf = 30
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["encoder"] == "libx264 (software, CRF 30)"
    vp9 = tmp_path / "flyover.webm"
    cfg.video.codec = "vp9"
    recompose(paths.root, vp9, cfg)
    assert probe_video(vp9)["n_frames"] == read_manifest(paths)["n_frames"]
    assert read_manifest(paths)["encoder"] == "libvpx-vp9 (software, CRF 30)"


def _failing_hardware_writer(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """FfmpegWriter whose hardware encodes fail after the first frame; returns the encoder names it was given."""
    used: list[str] = []
    real = pipeline_mod.FfmpegWriter

    class Writer(real):  # type: ignore[misc, valid-type]
        def __init__(self, out_path, width, height, fps, encoder=None, log_path=None) -> None:  # type: ignore[no-untyped-def]
            used.append(encoder.name if encoder else "default")
            self._fail = bool(encoder and encoder.hardware)
            super().__init__(out_path, width, height, fps, encoder, log_path)

        def write(self, frame) -> None:  # type: ignore[no-untyped-def]
            if self._fail and self.frames_written:
                raise EncoderError("VideoToolbox session lost")
            super().write(frame)

    monkeypatch.setattr(pipeline_mod, "FfmpegWriter", Writer)
    hardware = VideoEncoder("h264", "h264_videotoolbox", True, quality=60)
    monkeypatch.setattr(pipeline_mod, "select_encoder", _select_with_hardware(hardware))
    return used


def _select_with_hardware(hardware: VideoEncoder):  # type: ignore[no-untyped-def]
    from gpxflyover.video.encoder import select_encoder as real_select

    def select(codec="h264", encoder="auto", **kwargs):  # type: ignore[no-untyped-def]
        if encoder != "software":
            return hardware
        return real_select(codec, "software", **kwargs)

    return select


def test_auto_encoder_falls_back_to_software_when_hardware_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    used = _failing_hardware_writer(monkeypatch)
    cfg = _cfg(tmp_path)
    out = tmp_path / "flyover.mp4"
    render(FIXTURE, out, cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    assert used == ["h264_videotoolbox", "libx264"]
    assert probe_video(out)["n_frames"] > 0
    paths = run_paths(cfg.work_dir, FIXTURE, scene_hash(FIXTURE, cfg))
    assert read_manifest(paths)["encoder"].startswith("libx264 (software")


def test_forced_hardware_encoder_does_not_fall_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    used = _failing_hardware_writer(monkeypatch)
    cfg = _cfg(tmp_path, video={"encoder": "hardware"})
    with pytest.raises(EncoderError, match="session lost"):
        render(FIXTURE, tmp_path / "flyover.mp4", cfg, renderer_factory=_factory(CountingRenderer(640, 360)))
    assert used == ["h264_videotoolbox"]
    assert not (tmp_path / "flyover.mp4").exists()
