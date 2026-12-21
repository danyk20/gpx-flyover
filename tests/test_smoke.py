"""Every module of the package imports, and the console command `version` works."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

from gpxflyover import __version__

MODULES = (
    "gpxflyover",
    "gpxflyover.__main__",
    "gpxflyover.models",
    "gpxflyover.config",
    "gpxflyover.geo",
    "gpxflyover.smoothing",
    "gpxflyover.io",
    "gpxflyover.io.gpx_reader",
    "gpxflyover.processing",
    "gpxflyover.processing.clean",
    "gpxflyover.processing.metrics",
    "gpxflyover.timeline",
    "gpxflyover.frames",
    "gpxflyover.enrich",
    "gpxflyover.enrich.osm_labels",
    "gpxflyover.enrich.timezone",
    "gpxflyover.enrich.photos",
    "gpxflyover.camera",
    "gpxflyover.camera.rig",
    "gpxflyover.camera.shots",
    "gpxflyover.camera.planner",
    "gpxflyover.camera.director",
    "gpxflyover.camera.occlusion",
    "gpxflyover.render",
    "gpxflyover.render.base",
    "gpxflyover.render.fake",
    "gpxflyover.render.cesium",
    "gpxflyover.render.cesium.server",
    "gpxflyover.render.cesium.providers",
    "gpxflyover.render.cesium.renderer",
    "gpxflyover.hud",
    "gpxflyover.hud.base",
    "gpxflyover.hud.units",
    "gpxflyover.hud.fonts",
    "gpxflyover.hud.theme",
    "gpxflyover.hud.widgets",
    "gpxflyover.hud.widgets.stats",
    "gpxflyover.hud.widgets.title",
    "gpxflyover.hud.widgets.photo_card",
    "gpxflyover.hud.widgets.elevation",
    "gpxflyover.hud.widgets.minimap",
    "gpxflyover.hud.layouts",
    "gpxflyover.hud.compositor",
    "gpxflyover.video",
    "gpxflyover.video.encoder",
    "gpxflyover.workdir",
    "gpxflyover.pipeline",
    "gpxflyover.cli",
    "gpxflyover.presets",
)


@pytest.mark.parametrize("modname", MODULES)
def test_module_imports(modname: str) -> None:
    importlib.import_module(modname)


def test_version_string() -> None:
    assert __version__ == "0.1.0"


def test_cli_version_command_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "gpxflyover", "version"], capture_output=True, text=True, check=False, timeout=120
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == __version__


def test_console_script_version_exits_zero() -> None:
    script = Path(sys.executable).parent / "gpxflyover"
    if not script.exists():
        pytest.skip("console script not installed in this environment")
    result = subprocess.run([str(script), "version"], capture_output=True, text=True, check=False, timeout=120)
    assert result.returncode == 0, result.stderr
    assert __version__ in result.stdout
