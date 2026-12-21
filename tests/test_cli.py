"""CLI tests (WP-19). Pipeline and workdir functions are replaced by recording fakes; no browser, no network.

Integration tests at the end run the real pipeline with --backend fake; they skip while pipeline.prepare
raises NotImplementedError (WP-18 not merged).
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from typer.testing import CliRunner

from gpxflyover import cli, pipeline, workdir
from gpxflyover.config import AppConfig
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.pipeline import PipelineError
from gpxflyover.processing.clean import clean_track
from gpxflyover.video.encoder import probe_video

REPO_ROOT = Path(__file__).resolve().parent.parent
CLIMB = REPO_ROOT / "tests" / "fixtures" / "climb_loop.gpx"
TOKEN_VARS = ("CESIUM_ION_TOKEN", "GOOGLE_MAPS_API_KEY")

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run in a temporary directory (no repository .env) and without tokens in the environment."""
    monkeypatch.chdir(tmp_path)
    for name in TOKEN_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_workdir(monkeypatch: pytest.MonkeyPatch) -> None:
    """workdir functions are WP-18 stubs: replace the ones the CLI calls for run-directory names and manifests."""
    monkeypatch.setattr(workdir, "scene_hash", lambda gpx, cfg, photos=(): "0123456789abcdef")
    monkeypatch.setattr(
        workdir,
        "run_paths",
        lambda work_dir, gpx, h: SimpleNamespace(root=Path(work_dir) / f"{Path(gpx).stem}-{h[:10]}"),
    )
    monkeypatch.setattr(workdir, "paths_for_root", lambda root: Path(root))
    monkeypatch.setattr(workdir, "read_manifest", lambda paths: {})


class _Recorder:
    """Callable fake that records its arguments and returns the output path."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append({"args": args, "kwargs": kwargs})
        return args[1] if len(args) > 1 else None

    @property
    def cfg(self) -> AppConfig:
        call = self.calls[-1]
        return call["args"][2] if len(call["args"]) > 2 else call["kwargs"]["cfg"]


@pytest.fixture
def render_fake(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(pipeline, "render", recorder)
    return recorder


@pytest.fixture
def still_fake(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(pipeline, "render_still", recorder)
    return recorder


# ---------------------------------------------------------------- help, version
def test_help_lists_the_commands() -> None:
    result = runner.invoke(cli.app, ["--help"])
    assert result.exit_code == 0
    for command in ("render", "still", "info", "compose", "doctor", "version"):
        assert command in result.output


def test_version_prints_version() -> None:
    result = runner.invoke(cli.app, ["version"])
    assert result.exit_code == 0
    assert result.output.strip() == "0.1.0"


# ---------------------------------------------------------------- parse_set_options
def test_parse_set_options_nested_keys_and_yaml_types() -> None:
    parsed = cli.parse_set_options(
        [
            "camera.mode=orbit",
            "video.fps=24",
            "hud.show_minimap=true",
            "photos.folder=null",
            "labels.kinds=[peak, city]",
        ]
    )
    assert parsed == {
        "camera": {"mode": "orbit"},
        "video": {"fps": 24},
        "hud": {"show_minimap": True},
        "photos": {"folder": None},
        "labels": {"kinds": ["peak", "city"]},
    }


def test_parse_set_options_empty_value_is_none() -> None:
    assert cli.parse_set_options(["hud.title="]) == {"hud": {"title": None}}


def test_parse_set_options_merges_items_of_one_section() -> None:
    parsed = cli.parse_set_options(["video.fps=24", "video.duration_s=12"])
    assert parsed == {"video": {"fps": 24, "duration_s": 12}}


def test_parse_set_options_top_level_key() -> None:
    assert cli.parse_set_options(["work_dir=out/w"]) == {"work_dir": "out/w"}


@pytest.mark.parametrize("item", ["camera.mode", "=5", "a..b=1", ".fps=1", "video.=1", "a=[1"])
def test_parse_set_options_rejects_bad_items(item: str) -> None:
    with pytest.raises(ValueError, match=r"--set|YAML"):
        cli.parse_set_options([item])


# ---------------------------------------------------------------- render: config precedence
def test_render_passes_flags_into_config(render_fake: _Recorder) -> None:
    result = runner.invoke(
        cli.app,
        [
            "render",
            str(CLIMB),
            "--format",
            "vertical",
            "--provider",
            "swisstopo",
            "--duration",
            "12",
            "--no-labels",
            "--set",
            "camera.pitch_deg=-40",
        ],
    )
    assert result.exit_code == 0, result.output
    cfg = render_fake.cfg
    assert cfg.video.format == "vertical"
    assert cfg.renderer.provider == "swisstopo"
    assert cfg.video.duration_s == 12
    assert cfg.labels.enabled is False
    assert cfg.camera.pitch_deg == -40
    assert render_fake.calls[-1]["args"][1] == Path("climb_loop_vertical.mp4")


def test_render_preview_adds_draft_after_presets(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--preset", "vertical", "--preview"])
    assert result.exit_code == 0, result.output
    cfg = render_fake.cfg
    assert cfg.video.format == "vertical"  # from the preset
    assert cfg.video.fps == 10  # draft preset applied last
    assert cfg.renderer.quality == "draft"


def test_render_set_beats_flags(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--duration", "12", "--set", "video.duration_s=20"])
    assert result.exit_code == 0, result.output
    assert render_fake.cfg.video.duration_s == 20


def test_render_config_file_beats_presets(render_fake: _Recorder, tmp_path: Path) -> None:
    config = tmp_path / "my.yaml"
    config.write_text("video:\n  fps: 24\n", encoding="utf-8")
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--config", str(config), "--preset", "draft"])
    assert result.exit_code == 0, result.output
    assert render_fake.cfg.video.fps == 24


def test_render_resume_and_clean_flags(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--no-resume", "--clean"])
    assert result.exit_code == 0, result.output
    kwargs = render_fake.calls[-1]["kwargs"]
    assert kwargs["resume"] is False
    assert kwargs["clean_frames"] is True


def test_render_keyboard_interrupt_exits_130(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> None:
    def interrupted(*args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "render", interrupted)
    result = runner.invoke(cli.app, ["render", str(CLIMB)])
    assert result.exit_code == 130
    assert "interrupted; run the same command again to resume" in result.output


# ---------------------------------------------------------------- render: errors
def test_pipeline_error_is_one_line_exit_1(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise PipelineError("boom")

    monkeypatch.setattr(pipeline, "render", boom)
    result = runner.invoke(cli.app, ["render", str(CLIMB)])
    assert result.exit_code == 1
    assert "error: boom" in result.output
    assert "Traceback" not in result.output


def test_bad_set_value_is_validation_error_without_traceback(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--set", "video.fps=abc"])
    assert result.exit_code == 1
    assert "error:" in result.output
    assert "video.fps" in result.output
    assert "Traceback" not in result.output


def test_unknown_preset_exit_1(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--preset", "nope"])
    assert result.exit_code == 1
    assert "error:" in result.output
    assert "nope" in result.output


def test_malformed_set_option_exit_2(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--set", "novalue"])
    assert result.exit_code == 2
    assert "novalue" in result.output


def test_unknown_format_is_usage_error(render_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["render", str(CLIMB), "--format", "wide"])
    assert result.exit_code == 2


def test_verbose_keeps_traceback(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise PipelineError("boom")

    monkeypatch.setattr(pipeline, "render", boom)
    result = runner.invoke(cli.app, ["--verbose", "render", str(CLIMB)])
    assert result.exit_code != 0
    assert isinstance(result.exception, PipelineError)


# ---------------------------------------------------------------- still
def test_still_fraction_and_default_output(still_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["still", str(CLIMB), "--at", "0.5"])
    assert result.exit_code == 0, result.output
    call = still_fake.calls[-1]["args"]
    assert call[1] == Path("climb_loop_still.png")
    assert call[3] == 0.5


def test_still_seconds_suffix_is_divided_by_duration(still_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["still", str(CLIMB), "--at", "30s", "--duration", "60"])
    assert result.exit_code == 0, result.output
    assert still_fake.calls[-1]["args"][3] == 0.5


def test_still_out_of_range_is_usage_error(still_fake: _Recorder) -> None:
    result = runner.invoke(cli.app, ["still", str(CLIMB), "--at", "2"])
    assert result.exit_code == 2
    assert not still_fake.calls


def test_still_keyboard_interrupt_exits_130(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> None:
    def interrupted(*args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "render_still", interrupted)
    result = runner.invoke(cli.app, ["still", str(CLIMB), "--at", "0.5"])
    assert result.exit_code == 130
    assert "interrupted" in result.output


# ---------------------------------------------------------------- info
def test_info_describes_the_fixture() -> None:
    result = runner.invoke(cli.app, ["info", str(CLIMB)])
    assert result.exit_code == 0, result.output
    assert "3.1" in result.output
    assert "swisstopo" in result.output


def test_info_missing_file_exit_1() -> None:
    result = runner.invoke(cli.app, ["info", "does_not_exist.gpx"])
    assert result.exit_code == 1
    assert "error:" in result.output


def test_info_with_empty_photo_folder(tmp_path: Path) -> None:
    folder = tmp_path / "photos"
    folder.mkdir()
    result = runner.invoke(cli.app, ["info", str(CLIMB), "--photos", str(folder)])
    assert result.exit_code == 0, result.output
    assert "Photos found" in result.output
    assert "Not placed" in result.output


def test_info_shows_cleaning_row_and_hides_cleaning_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="gpxflyover")
    kept = len(clean_track(read_gpx(CLIMB)))
    total = len(read_gpx(CLIMB).points)
    caplog.clear()  # the expected values above run clean_track themselves and log
    result = runner.invoke(cli.app, ["info", str(CLIMB)])
    assert result.exit_code == 0, result.output
    assert "Cleaning" in result.output
    assert f"kept {kept} of {total} points" in result.output
    assert not [record for record in caplog.records if "track cleaning" in record.getMessage()]


def test_info_with_verbose_flag_shows_cleaning_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="gpxflyover")
    result = runner.invoke(cli.app, ["-v", "info", str(CLIMB)])
    assert result.exit_code == 0, result.output
    assert any("track cleaning" in record.getMessage() for record in caplog.records)


def test_info_restores_gpxflyover_logger_level() -> None:
    logger = logging.getLogger("gpxflyover")
    before = logger.level
    try:
        # main() sets INFO at start-up; the root callback then sets INFO (no -v) or DEBUG (-v) for the whole run.
        logger.setLevel(logging.INFO)
        result = runner.invoke(cli.app, ["info", str(CLIMB)])
        assert result.exit_code == 0, result.output
        assert logger.level == logging.INFO
        result = runner.invoke(cli.app, ["-v", "info", str(CLIMB)])
        assert result.exit_code == 0, result.output
        assert logger.level == logging.DEBUG
    finally:
        logger.setLevel(before)


# ---------------------------------------------------------------- compose
def _manifest_config() -> dict[str, Any]:
    return AppConfig().model_dump(mode="json")


@pytest.fixture
def compose_fake(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    recorder = _Recorder()
    monkeypatch.setattr(pipeline, "recompose", recorder)
    monkeypatch.setattr(workdir, "paths_for_root", lambda root: Path(root))
    monkeypatch.setattr(workdir, "read_manifest", lambda paths: {"config": _manifest_config(), "gpx_path": str(CLIMB)})
    return recorder


def test_compose_without_options_passes_none(compose_fake: _Recorder, tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    result = runner.invoke(cli.app, ["compose", str(run_dir)])
    assert result.exit_code == 0, result.output
    call = compose_fake.calls[-1]["args"]
    assert call[1] == Path("run.mp4")
    assert call[2] is None


def test_compose_no_hud_and_set_merge_into_manifest_config(compose_fake: _Recorder, tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    result = runner.invoke(cli.app, ["compose", str(run_dir), "--no-hud", "--set", "hud.units=imperial", "-o", "b.mp4"])
    assert result.exit_code == 0, result.output
    cfg = compose_fake.calls[-1]["args"][2]
    assert isinstance(cfg, AppConfig)
    assert cfg.hud.enabled is False
    assert cfg.hud.units == "imperial"
    assert compose_fake.calls[-1]["args"][1] == Path("b.mp4")


def test_compose_reports_the_encoder_and_takes_codec_settings(
    compose_fake: _Recorder, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    manifest = {
        "config": _manifest_config(),
        "gpx_path": str(CLIMB),
        "encoder": "hevc_videotoolbox (hardware, quality 55)",
    }
    monkeypatch.setattr(workdir, "read_manifest", lambda paths: manifest)
    result = runner.invoke(
        cli.app, ["compose", str(tmp_path / "run"), "--set", "video.codec=hevc", "--set", "video.bitrate_mbps=6"]
    )
    assert result.exit_code == 0, result.output
    assert "with hevc_videotoolbox (hardware, quality 55)" in " ".join(result.output.split())
    cfg = compose_fake.calls[-1]["args"][2]
    assert (cfg.video.codec, cfg.video.bitrate_mbps) == ("hevc", 6.0)


def test_compose_not_a_run_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(workdir, "paths_for_root", lambda root: Path(root))
    monkeypatch.setattr(workdir, "read_manifest", lambda paths: {})
    result = runner.invoke(cli.app, ["compose", str(tmp_path), "--no-hud"])
    assert result.exit_code == 1
    assert "not a gpxflyover run directory" in result.output


# ---------------------------------------------------------------- doctor
def test_doctor_offline_exit_code_and_no_token_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CESIUM_ION_TOKEN", "secret-test-value")
    result = runner.invoke(cli.app, ["doctor", "--no-browser", "--no-network"])
    assert result.exit_code in (0, 1), result.output
    assert "ffmpeg" in result.output
    assert "secret-test-value" not in result.output
    assert "set" in result.output


def test_doctor_reports_missing_token_without_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CESIUM_ION_TOKEN", raising=False)
    result = runner.invoke(cli.app, ["doctor", "--no-browser", "--no-network", "--provider", "cesium"])
    assert "missing" in result.output
    assert "CESIUM_ION_TOKEN" in result.output


def test_swissimage_tile_url_points_at_zurich() -> None:
    url = cli._swissimage_tile_url()
    assert url.startswith("https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/10/")
    assert url.endswith("/536/358.jpeg")


def test_network_check_api_answer_counts_and_overpass_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    """G4: api.cesium.com answers 405 to a bare GET (reachable); an Overpass timeout is a warning, not a fail."""
    import urllib.error

    class _Response:
        def __enter__(self) -> _Response:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read(self, n: int = -1) -> bytes:
            return b"x"

    def fake_urlopen(request: Any, timeout: float, context: Any) -> _Response:
        url = request.full_url
        assert request.get_header("User-agent", "").startswith("gpxflyover/")
        if url.startswith("https://api.cesium.com/"):
            raise urllib.error.HTTPError(url, 405, "Method Not Allowed", None, None)  # type: ignore[arg-type]
        if "overpass" in url:
            raise TimeoutError("The read operation timed out")
        if "layer.json" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)  # type: ignore[arg-type]
        return _Response()

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    checks = {check.name: check for check in cli._check_network(AppConfig())}
    assert checks["Network: Cesium ion"].status == "ok"
    assert checks["Network: CesiumJS"].status == "ok"
    assert checks["Network: swisstopo layer"].status == "fail"  # a file URL still needs a 2xx answer
    assert "HTTP 404" in checks["Network: swisstopo layer"].detail
    overpass = checks["Network: Overpass"]
    assert overpass.status == "warn"
    assert "timed out" in overpass.detail and "without place labels" in overpass.detail
    assert not any(check.blocking for check in checks.values())


# ---------------------------------------------------------------- integration (real pipeline, fake renderer)
def _prepare_or_skip() -> None:
    try:
        pipeline.prepare(CLIMB, AppConfig(), fetch_labels=False)
    except NotImplementedError:
        pytest.skip("WP-18 pipeline not merged yet")


def _only_run_dir(work: Path) -> Path:
    manifests = sorted(work.glob("*/manifest.json"))
    assert len(manifests) == 1, manifests
    return manifests[0].parent


def test_integration_render_fake_backend_and_resume(tmp_path: Path) -> None:
    _prepare_or_skip()
    work = tmp_path / "w"
    out = tmp_path / "a.mp4"
    args = [
        "render",
        str(CLIMB),
        "--backend",
        "fake",
        "--preview",
        "--duration",
        "3",
        "--no-labels",
        "--set",
        f"work_dir={work}",
        "-o",
        str(out),
    ]
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    info = probe_video(out)
    assert (info["width"], info["height"], info["n_frames"]) == (640, 360, 30)

    frames = sorted((_only_run_dir(work) / "frames").glob("*.jpg"))
    assert len(frames) == 30
    before = {frame.name: frame.stat().st_mtime_ns for frame in frames}

    again = runner.invoke(cli.app, args)
    assert again.exit_code == 0, again.output
    after = {frame.name: frame.stat().st_mtime_ns for frame in frames}
    assert after == before  # resume: no frame was rendered again


def test_integration_still_writes_png(tmp_path: Path) -> None:
    _prepare_or_skip()
    out = tmp_path / "still.png"
    result = runner.invoke(
        cli.app,
        [
            "still",
            str(CLIMB),
            "--backend",
            "fake",
            "--preview",
            "--duration",
            "3",
            "--no-labels",
            "--at",
            "0.5",
            "-o",
            str(out),
        ],
    )
    assert result.exit_code == 0, result.output
    with Image.open(out) as image:
        assert image.size == (640, 360)


def test_integration_compose_units_and_guard(tmp_path: Path) -> None:
    _prepare_or_skip()
    work = tmp_path / "w"
    first = runner.invoke(
        cli.app,
        [
            "render",
            str(CLIMB),
            "--backend",
            "fake",
            "--preview",
            "--duration",
            "3",
            "--no-labels",
            "--set",
            f"work_dir={work}",
            "-o",
            str(tmp_path / "a.mp4"),
        ],
    )
    assert first.exit_code == 0, first.output
    run_dir = _only_run_dir(work)

    ok = runner.invoke(cli.app, ["compose", str(run_dir), "--set", "hud.units=imperial", "-o", str(tmp_path / "b.mp4")])
    assert ok.exit_code == 0, ok.output
    assert (tmp_path / "b.mp4").exists()

    bad = runner.invoke(cli.app, ["compose", str(run_dir), "--set", "camera.seed=3", "-o", str(tmp_path / "c.mp4")])
    assert bad.exit_code == 1
    assert "render" in bad.output


# ---------------------------------------------------------------- render: Playwright call log (WP-20f)
_PLAYWRIGHT_LAUNCH_ERROR = (
    "rendering failed at frame 0: BrowserType.launch_persistent_context: Failed to create a ProcessSingleton\n"
    "Call log:\n"
    "  - <launching> /path/to/chromium --user-data-dir=/cache/chromium-profile --no-sandbox\n"
    "  - <launched> pid=123\n"
)


def test_playwright_call_log_is_dropped_from_the_error_line(
    monkeypatch: pytest.MonkeyPatch, fake_workdir: None
) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise PipelineError(_PLAYWRIGHT_LAUNCH_ERROR)

    monkeypatch.setattr(pipeline, "render", boom)
    result = runner.invoke(cli.app, ["render", str(CLIMB)])
    assert result.exit_code == 1
    error_lines = [line for line in result.output.splitlines() if line.startswith("error:")]
    assert len(error_lines) == 1, result.output
    assert "rendering failed at frame 0" in error_lines[0]
    assert "Call log" not in result.output
    assert "<launching>" not in result.output
    assert "Traceback" not in result.output


def test_verbose_keeps_playwright_error_unchanged(monkeypatch: pytest.MonkeyPatch, fake_workdir: None) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise PipelineError(_PLAYWRIGHT_LAUNCH_ERROR)

    monkeypatch.setattr(pipeline, "render", boom)
    result = runner.invoke(cli.app, ["--verbose", "render", str(CLIMB)])
    assert result.exit_code != 0
    assert isinstance(result.exception, PipelineError)
    assert str(result.exception) == _PLAYWRIGHT_LAUNCH_ERROR


def test_doctor_lists_every_codec(monkeypatch: pytest.MonkeyPatch) -> None:
    from gpxflyover.video import encoder as encoder_mod

    monkeypatch.setattr(encoder_mod, "available_encoders", lambda exe=None: frozenset({"libx264", "libvpx-vp9"}))
    monkeypatch.setattr(
        encoder_mod,
        "hardware_encoder",
        lambda codec, *, vt_quality=None, exe=None: (
            encoder_mod.VideoEncoder("h264", "h264_videotoolbox", True, quality=60) if codec == "h264" else None
        ),
    )
    checks = {check.name: check for check in cli._check_ffmpeg()}
    assert checks["ffmpeg codec h264"].status == "ok"
    assert "h264_videotoolbox (hardware, preferred)" in checks["ffmpeg codec h264"].detail
    assert "libx264 (software)" in checks["ffmpeg codec h264"].detail
    assert checks["ffmpeg codec vp9"].status == "ok"
    assert checks["ffmpeg codec hevc"].status == "warn"
    assert checks["ffmpeg codec av1"].status == "warn"
    monkeypatch.setattr(encoder_mod, "available_encoders", lambda exe=None: frozenset())
    monkeypatch.setattr(encoder_mod, "hardware_encoder", lambda codec, *, vt_quality=None, exe=None: None)
    h264 = {check.name: check for check in cli._check_ffmpeg()}["ffmpeg codec h264"]
    assert (h264.status, h264.blocking) == ("fail", True)
