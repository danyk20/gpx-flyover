"""Real-render end-to-end tests (WP-20b): Cesium headless browser + swisstopo tiles, draft quality.

Both tests need Chromium, internet access to swisstopo tiles, and take about a minute each. Labels stay off, so no
Overpass request is sent. Nothing here prints or logs coordinates.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from gpxflyover.config import load_config
from gpxflyover.pipeline import render
from gpxflyover.video.encoder import probe_video
from gpxflyover.workdir import paths_for_root, read_manifest


def _render_swisstopo_draft(gpx: Path, tmp_path: Path) -> tuple[Path, Path, object]:
    """Render gpx as a 3-second swisstopo draft with the real Cesium renderer; return (out, run_dir, cfg)."""
    cfg = load_config(
        presets=["draft"],
        overrides={
            "renderer": {"provider": "swisstopo"},
            "video": {"duration_s": 3},
            "labels": {"enabled": False},
            "work_dir": str(tmp_path / "work"),
        },
    )
    out = render(gpx, tmp_path / "out.mp4", cfg)
    run_dirs = [
        path
        for path in (tmp_path / "work").iterdir()
        if path.is_dir() and path.name != "cache" and (path / "manifest.json").exists()
    ]
    assert len(run_dirs) == 1, f"expected one run directory, found {sorted(p.name for p in run_dirs)}"
    return out, run_dirs[0], cfg


def _check_render(gpx: Path, tmp_path: Path) -> None:
    out, run_dir, cfg = _render_swisstopo_draft(gpx, tmp_path)

    # output video: draft preset, 3 s at 10 fps
    info = probe_video(out)
    assert info["width"] == 640
    assert info["height"] == 360
    assert info["fps"] == 10
    assert info["n_frames"] == 30

    # manifest of the run directory
    manifest = read_manifest(paths_for_root(run_dir))
    assert manifest["status"] == "encoded"
    assert manifest["n_frames"] == 30
    assert manifest["incomplete_frames"] == []
    assert any("swisstopo" in entry for entry in manifest["attribution"])

    # a middle raw frame is a textured image, not a flat colour
    frame = np.asarray(Image.open(run_dir / "frames" / "000015.jpg").convert("L"), dtype=np.float64)
    assert 20 < frame.mean() < 235
    assert frame.std() > 5

    # resume: nothing left to render, so no renderer may open; frame files stay untouched
    frames = sorted((run_dir / "frames").glob("*.jpg"))
    mtimes = {path: path.stat().st_mtime_ns for path in frames}

    def _no_renderer(*_args: object, **_kwargs: object) -> None:
        pytest.fail("renderer opened on resume")

    again = render(gpx, tmp_path / "out.mp4", cfg, renderer_factory=_no_renderer)
    assert again == out
    assert {path: path.stat().st_mtime_ns for path in frames} == mtimes


@pytest.mark.cesium
@pytest.mark.slow
def test_demo_draft_render_swisstopo(demo_gpx: Path, tmp_path: Path) -> None:
    _check_render(demo_gpx, tmp_path)


@pytest.mark.cesium
@pytest.mark.slow
def test_synthetic_draft_render_swisstopo(fixtures_dir: Path, tmp_path: Path) -> None:
    _check_render(fixtures_dir / "climb_loop.gpx", tmp_path)
