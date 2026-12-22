"""Command-line interface: render, still, info, compose, doctor and version (WP-19).

Heavy modules (Playwright) are imported only where they are needed, so `--help` and `info` stay fast.
"""

from __future__ import annotations

import logging
import math
import os
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import truststore
import typer
import yaml
from dotenv import load_dotenv
from pydantic import ValidationError
from rich.console import Console
from rich.logging import RichHandler
from rich.markup import escape
from rich.progress import BarColumn, MofNCompleteColumn, Progress, ProgressColumn, Task, TaskID, TimeElapsedColumn
from rich.table import Table
from rich.text import Text

from gpxflyover import __version__, pipeline, workdir
from gpxflyover.camera.shots import auto_range_m
from gpxflyover.config import AppConfig, deep_merge, load_config
from gpxflyover.enrich.photos import find_photos, match_photos, read_photo_meta
from gpxflyover.enrich.timezone import resolve_timezone
from gpxflyover.geo import bbox, haversine_m
from gpxflyover.hud.fonts import resolve_font_paths
from gpxflyover.hud.units import (
    format_cadence,
    format_distance,
    format_duration,
    format_elevation,
    format_hr,
    format_pace,
    format_speed,
    resolve_cadence_multiplier,
    resolve_speed_mode,
)
from gpxflyover.io.gpx_reader import read_gpx
from gpxflyover.pipeline import PipelineError
from gpxflyover.processing.clean import clean_track
from gpxflyover.processing.metrics import compute_metrics
from gpxflyover.render.cesium.providers import ProviderError, check_coverage
from gpxflyover.video import encoder as encoder_mod
from gpxflyover.video.encoder import EncoderError, ffmpeg_exe

_ProgressCallback = Callable[[str, int, int], None]
_FormatName = Literal["landscape", "vertical", "square"]
_ProviderName = Literal["cesium", "swisstopo", "google3d"]
_QualityName = Literal["draft", "standard", "high"]
_CameraName = Literal["auto", "chase", "side", "front", "orbit", "overview"]
_UnitsName = Literal["metric", "imperial"]
_BackendName = Literal["cesium", "fake"]
_PROVIDERS = ("cesium", "swisstopo", "google3d")  # order used by `info` coverage and the doctor


_CONSOLE = Console()
_ERR_CONSOLE = Console(stderr=True)
_HANDLED_ERRORS = (PipelineError, ProviderError, EncoderError, FileNotFoundError, ValueError, KeyError, ValidationError)
_INTERRUPTED_EXIT = 130

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="gpxflyover: turn a GPX track into a cinematic 3D flyover MP4.",
)

# ---------------------------------------------------------------- shared option declarations
_OutputOpt = Annotated[Path | None, typer.Option("--output", "-o", help="Output file.")]
_ConfigOpt = Annotated[Path | None, typer.Option("--config", help="YAML config file (applied over the presets).")]
_PresetOpt = Annotated[
    list[str] | None, typer.Option("--preset", metavar="NAME", help="Preset name; repeat for several, in order.")
]
_FormatOpt = Annotated[_FormatName | None, typer.Option("--format", help="Video format (video.format).")]
_ProviderOpt = Annotated[_ProviderName | None, typer.Option("--provider", help="Tile provider (renderer.provider).")]
_BackendOpt = Annotated[
    _BackendName | None,
    typer.Option("--backend", hidden=True, help="Renderer backend."),
]
_QualityOpt = Annotated[_QualityName | None, typer.Option("--quality", help="Render quality (renderer.quality).")]
_DurationOpt = Annotated[
    float | None, typer.Option("--duration", metavar="SECONDS", help="Video length (video.duration_s).")
]
_FpsOpt = Annotated[int | None, typer.Option("--fps", metavar="N", help="Frames per second (video.fps).")]
_PhotosOpt = Annotated[Path | None, typer.Option("--photos", metavar="DIR", help="Photo folder (photos.folder).")]
_NoLabelsOpt = Annotated[bool, typer.Option("--no-labels", help="Disable place labels (labels.enabled = false).")]
_CameraOpt = Annotated[_CameraName | None, typer.Option("--camera", help="Camera mode (camera.mode).")]
_UnitsOpt = Annotated[_UnitsName | None, typer.Option("--units", help="HUD units (hud.units).")]
_TitleOpt = Annotated[str | None, typer.Option("--title", metavar="TEXT", help="HUD title (hud.title).")]
_PreviewOpt = Annotated[bool, typer.Option("--preview", help="Add the draft preset after the --preset ones.")]
_HeadedOpt = Annotated[bool, typer.Option("--headed", help="Show the browser window (debugging).")]
_SetOpt = Annotated[
    list[str] | None,
    typer.Option("--set", metavar="KEY=VALUE", help="Any config field, e.g. camera.pitch_deg=-40 (applied last)."),
]


# ---------------------------------------------------------------- callback and logging
@app.callback()
def _root(
    ctx: typer.Context,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Debug logging; full tracebacks on errors.")] = False,
) -> None:
    """gpxflyover: turn a GPX track into a 3D flyover MP4."""
    ctx.obj = {"verbose": verbose}
    logging.getLogger("gpxflyover").setLevel(logging.DEBUG if verbose else logging.INFO)


@app.command()
def version() -> None:
    """Print the gpxflyover version."""
    typer.echo(__version__)


def _configure_logging() -> None:
    """Rich handler on the "gpxflyover" logger (idempotent)."""
    logger = logging.getLogger("gpxflyover")
    if not any(isinstance(handler, RichHandler) for handler in logger.handlers):
        logger.addHandler(RichHandler(show_path=False))
    logger.setLevel(logging.INFO)


def _verbose(ctx: typer.Context) -> bool:
    return bool((ctx.obj or {}).get("verbose", False))


@contextmanager
def _quiet_info_logs(ctx: typer.Context) -> Iterator[None]:
    """Hide INFO records of the "gpxflyover" logger unless -v was given; restore the level afterwards."""
    logger = logging.getLogger("gpxflyover")
    previous = logger.level
    if not _verbose(ctx):
        logger.setLevel(logging.WARNING)
    try:
        yield
    finally:
        logger.setLevel(previous)


_CALL_LOG_MARKER = "\nCall log:"  # Playwright appends its launch call log after this marker


def _error_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in err['loc']) or 'config'}: {err['msg']}" for err in exc.errors()
        )
    text = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
    return text.split(_CALL_LOG_MARKER, 1)[0].rstrip()


@contextmanager
def _friendly_errors(verbose: bool) -> Iterator[None]:
    """One red `error:` line and exit 1 for expected failures; tracebacks only with --verbose."""
    try:
        yield
    except _HANDLED_ERRORS as exc:
        if verbose:
            raise
        _ERR_CONSOLE.print(f"[red]error:[/red] {escape(_error_message(exc))}")
        raise typer.Exit(1) from None


# ---------------------------------------------------------------- --set parsing and config building
def parse_set_options(items: list[str]) -> dict[str, Any]:
    """["camera.mode=orbit", "video.fps=24"] -> {"camera": {"mode": "orbit"}, "video": {"fps": 24}}.

    Values are YAML-parsed; items for the same section are merged.
    """
    result: dict[str, Any] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep:
            raise ValueError(f"--set expects KEY=VALUE, got {item!r}")
        parts = [part.strip() for part in key.split(".")]
        if not key.strip() or any(not part for part in parts):
            raise ValueError(f"--set {item!r}: the key has an empty part")
        try:
            value = yaml.safe_load(raw)
        except yaml.YAMLError as exc:
            raise ValueError(f"--set {item!r}: the value is not valid YAML ({exc})") from None
        node: Any = value
        for part in reversed(parts):
            node = {part: node}
        result = deep_merge(result, node)
    return result


def _build_config(
    *,
    config: Path | None,
    presets: list[str] | None,
    fmt: str | None,
    provider: str | None,
    backend: str | None,
    quality: str | None,
    duration: float | None,
    fps: int | None,
    photos: Path | None,
    no_labels: bool,
    camera: str | None,
    units: str | None,
    title: str | None,
    preview: bool,
    headed: bool,
    sets: list[str] | None,
) -> AppConfig:
    """Precedence: defaults <- presets (--preset..., then draft for --preview) <- --config <- flags <- --set."""
    try:
        set_values = parse_set_options(sets or [])
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="'--set'") from None

    flags: dict[str, dict[str, Any]] = {}

    def put(section: str, key: str, value: Any) -> None:
        if value is not None:
            flags.setdefault(section, {})[key] = value

    put("video", "format", fmt)
    put("renderer", "provider", provider)
    put("renderer", "backend", backend)
    put("renderer", "quality", quality)
    put("video", "duration_s", duration)
    put("video", "fps", fps)
    put("photos", "folder", photos)
    if no_labels:
        put("labels", "enabled", False)
    put("camera", "mode", camera)
    put("hud", "units", units)
    put("hud", "title", title)
    if headed:
        put("renderer", "headless", False)

    all_presets = list(presets or [])
    if preview:
        all_presets.append("draft")
    overrides = deep_merge(flags, set_values)
    return load_config(config, presets=all_presets, overrides=overrides or None)


def _parse_at(value: str, duration_s: float) -> float:
    """`0.5` (fraction) or `30s` (seconds, divided by the video duration) -> fraction in [0, 1]."""
    text = value.strip().lower()
    try:
        fraction = float(text[:-1]) / duration_s if text.endswith("s") else float(text)
    except ValueError:
        raise typer.BadParameter(
            f"expected a fraction such as 0.5 or seconds such as 30s, got {value!r}", param_hint="'--at'"
        ) from None
    if not 0.0 <= fraction <= 1.0:
        raise typer.BadParameter(
            f"must be between 0 and 1 (or 0s to {duration_s:g}s), got {value!r}", param_hint="'--at'"
        )
    return fraction


def _photo_paths(cfg: AppConfig) -> list[Path]:
    return find_photos(cfg.photos.folder) if cfg.photos.folder is not None else []


def _frame_count(cfg: AppConfig) -> int:
    return int(round(cfg.video.duration_s * cfg.video.fps))


# ---------------------------------------------------------------- progress
class _EtaColumn(ProgressColumn):
    """ETA for tasks created with eta=True (the frame-rendering stage only)."""

    def render(self, task: Task) -> Text:
        if not task.fields.get("eta") or task.finished or task.total is None:
            return Text("")
        remaining = task.time_remaining
        return Text("" if remaining is None else f"ETA {format_duration(remaining)}", style="dim")


@contextmanager
def _progress_bars() -> Iterator[_ProgressCallback]:
    """A rich Progress with one task per pipeline stage, created the first time a stage reports."""
    with Progress(
        _StageText(),
        BarColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        _EtaColumn(),
        console=_CONSOLE,
        transient=False,
    ) as progress:
        tasks: dict[str, TaskID] = {}

        def on_progress(stage: str, done: int, total: int) -> None:
            if stage not in tasks:
                tasks[stage] = progress.add_task(stage, total=total or None, eta=stage == "render")
            progress.update(tasks[stage], completed=done, total=total or None)

        yield on_progress


class _StageText(ProgressColumn):
    """Stage name, fixed width."""

    def render(self, task: Task) -> Text:
        return Text(f"{task.description:<8}")


# ---------------------------------------------------------------- render
@app.command()
def render(
    ctx: typer.Context,
    gpx: Annotated[Path, typer.Argument(help="GPX track file.")],
    output: _OutputOpt = None,
    config: _ConfigOpt = None,
    preset: _PresetOpt = None,
    format: _FormatOpt = None,
    provider: _ProviderOpt = None,
    backend: _BackendOpt = None,
    quality: _QualityOpt = None,
    duration: _DurationOpt = None,
    fps: _FpsOpt = None,
    photos: _PhotosOpt = None,
    no_labels: _NoLabelsOpt = False,
    camera: _CameraOpt = None,
    units: _UnitsOpt = None,
    title: _TitleOpt = None,
    preview: _PreviewOpt = False,
    headed: _HeadedOpt = False,
    set_: _SetOpt = None,
    no_resume: Annotated[bool, typer.Option("--no-resume", help="Re-render every frame.")] = False,
    clean: Annotated[bool, typer.Option("--clean", help="Delete the frame files after encoding.")] = False,
) -> None:
    """Render a GPX track to an MP4 flyover (resumes an earlier run of the same scene)."""
    with _friendly_errors(_verbose(ctx)):
        load_dotenv(Path.cwd() / ".env")  # existing environment variables win
        cfg = _build_config(
            config=config,
            presets=preset,
            fmt=format,
            provider=provider,
            backend=backend,
            quality=quality,
            duration=duration,
            fps=fps,
            photos=photos,
            no_labels=no_labels,
            camera=camera,
            units=units,
            title=title,
            preview=preview,
            headed=headed,
            sets=set_,
        )
        out_path = output or Path(f"{gpx.stem}_{cfg.video.format}.mp4")
        raw_name = read_gpx(gpx).name or gpx.stem
        run_dir = workdir.run_paths(cfg.work_dir, gpx, workdir.scene_hash(gpx, cfg, _photo_paths(cfg))).root
        width, height = cfg.video.size()
        _CONSOLE.print(
            f"[bold]{escape(raw_name)}[/bold] · provider {cfg.renderer.provider} · {cfg.video.format} "
            f"{width}×{height} · {cfg.video.fps} fps · {_frame_count(cfg)} frames"
        )
        _CONSOLE.print(f"run directory: {escape(str(run_dir))}")
        try:
            with _progress_bars() as on_progress:
                pipeline.render(
                    gpx,
                    out_path,
                    cfg,
                    resume=not no_resume,
                    clean_frames=clean,
                    on_progress=on_progress,
                )
        except KeyboardInterrupt:
            _ERR_CONSOLE.print("interrupted; run the same command again to resume")
            raise typer.Exit(_INTERRUPTED_EXIT) from None
        _print_render_summary(out_path, run_dir, cfg)


def _print_render_summary(out_path: Path, run_dir: Path, cfg: AppConfig) -> None:
    manifest = workdir.read_manifest(workdir.paths_for_root(run_dir))
    stats = manifest.get("render_stats") or {}
    n_frames = manifest.get("n_frames")
    size_bytes = out_path.stat().st_size if out_path.exists() else None
    incomplete = manifest.get("incomplete_frames") or []
    attribution = manifest.get("attribution")
    if isinstance(attribution, list):
        attribution_text = "\n".join(str(line) for line in attribution) or "--"
    elif isinstance(attribution, str) and attribution:
        attribution_text = attribution
    else:
        attribution_text = "--"
    mean_ms = stats.get("mean_ms")

    table = Table(title="Render finished", show_header=False, title_justify="left")
    table.add_column(style="bold")
    table.add_column()
    table.add_row("Output", escape(str(out_path)))
    table.add_row("Size", "--" if size_bytes is None else f"{size_bytes / 1_000_000:.1f} MB")
    table.add_row("Encoder", escape(str(manifest.get("encoder") or "--")))
    if isinstance(n_frames, int):
        table.add_row("Duration", f"{n_frames / cfg.video.fps:.1f} s")
        table.add_row("Frames", str(n_frames))
    else:
        table.add_row("Duration", f"{cfg.video.duration_s:.1f} s")
        table.add_row("Frames", str(_frame_count(cfg)))
    table.add_row("Mean ms per frame", "--" if mean_ms is None else f"{float(mean_ms):.0f}")
    table.add_row("Incomplete frames", str(len(incomplete)))
    table.add_row("Attribution", escape(attribution_text))
    _CONSOLE.print(table)
    _CONSOLE.print(f"HUD and encoding changes need no re-render: gpxflyover compose {escape(str(run_dir))}")


# ---------------------------------------------------------------- still
@app.command()
def still(
    ctx: typer.Context,
    gpx: Annotated[Path, typer.Argument(help="GPX track file.")],
    at: Annotated[
        str, typer.Option("--at", metavar="VALUE", help="Fraction of the video (0.5) or seconds with s (30s).")
    ],
    output: _OutputOpt = None,
    config: _ConfigOpt = None,
    preset: _PresetOpt = None,
    format: _FormatOpt = None,
    provider: _ProviderOpt = None,
    backend: _BackendOpt = None,
    quality: _QualityOpt = None,
    duration: _DurationOpt = None,
    fps: _FpsOpt = None,
    photos: _PhotosOpt = None,
    no_labels: _NoLabelsOpt = False,
    camera: _CameraOpt = None,
    units: _UnitsOpt = None,
    title: _TitleOpt = None,
    preview: _PreviewOpt = False,
    headed: _HeadedOpt = False,
    set_: _SetOpt = None,
) -> None:
    """Render one frame of the flyover to a PNG."""
    with _friendly_errors(_verbose(ctx)):
        load_dotenv(Path.cwd() / ".env")
        cfg = _build_config(
            config=config,
            presets=preset,
            fmt=format,
            provider=provider,
            backend=backend,
            quality=quality,
            duration=duration,
            fps=fps,
            photos=photos,
            no_labels=no_labels,
            camera=camera,
            units=units,
            title=title,
            preview=preview,
            headed=headed,
            sets=set_,
        )
        fraction = _parse_at(at, cfg.video.duration_s)
        out_png = output or Path(f"{gpx.stem}_still.png")
        try:
            pipeline.render_still(gpx, out_png, cfg, fraction)
        except KeyboardInterrupt:
            _ERR_CONSOLE.print("interrupted")
            raise typer.Exit(_INTERRUPTED_EXIT) from None
        _CONSOLE.print(f"wrote {escape(str(out_png))}")


# ---------------------------------------------------------------- info
def _fmt(pair: tuple[str, str]) -> str:
    value, unit = pair
    return f"{value} {unit}".strip()


def _info_rows(gpx: Path, photos: Path | None) -> list[tuple[str, str]]:
    cfg = load_config()
    raw = read_gpx(gpx)
    track = clean_track(raw, flight=cfg.track_style.altitude == "gps")
    metrics = compute_metrics(track, cfg.metrics)
    summary = metrics.summary
    units = cfg.hud.units
    lat0, lon0 = float(track.lat[0]), float(track.lon[0])
    tz = resolve_timezone("auto", lat0, lon0)
    min_lat, min_lon, max_lat, max_lon = bbox(track.lat, track.lon)
    extent_m = max(
        float(haversine_m(min_lat, min_lon, max_lat, min_lon)),
        float(haversine_m(min_lat, min_lon, min_lat, max_lon)),
    )

    rows: list[tuple[str, str]] = [
        ("Name", raw.name or gpx.stem),
        ("Activity", track.activity_type or "--"),
        (
            "Start",
            "no timestamps"
            if track.start_time is None
            else track.start_time.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S %Z"),
        ),
        ("Elapsed", format_duration(summary.elapsed_s)),
        ("Moving", format_duration(summary.moving_s)),
        ("Distance", _fmt(format_distance(summary.distance_m, units))),
        (
            "Gain / loss",
            f"{_fmt(format_elevation(summary.gain_m, units))} / {_fmt(format_elevation(summary.loss_m, units))}",
        ),
        (
            "Min / max elevation",
            f"{_fmt(format_elevation(summary.ele_min_m, units))} / {_fmt(format_elevation(summary.ele_max_m, units))}",
        ),
    ]
    if resolve_speed_mode(cfg.hud.speed_mode, track.activity_type) == "pace":
        rows.append(
            (
                "Average / max pace",
                f"{_fmt(format_pace(summary.speed_avg_mps, units))} / "
                f"{_fmt(format_pace(summary.speed_max_mps, units))}",
            )
        )
    else:
        rows.append(
            (
                "Average / max speed",
                f"{_fmt(format_speed(summary.speed_avg_mps, units))} / "
                f"{_fmt(format_speed(summary.speed_max_mps, units))}",
            )
        )
    hr_avg = "--" if summary.hr_avg is None else _fmt(format_hr(summary.hr_avg))
    hr_max = "--" if summary.hr_max is None else _fmt(format_hr(summary.hr_max))
    rows.append(("Average / max heart rate", f"{hr_avg} / {hr_max}"))
    if summary.cad_avg is None:
        cadence = "--"
    else:
        cadence = _fmt(format_cadence(summary.cad_avg, resolve_cadence_multiplier(track.activity_type)))
    rows.append(("Average cadence", cadence))
    rows.append(("Cleaning", f"kept {len(track)} of {len(raw.points)} points"))
    segments = int(np.unique(track.segment).size)
    rows.extend(
        [
            ("Points / segments", f"{len(track)} / {segments}"),
            ("Sensors", ", ".join(sorted(track.sensors)) or "none"),
            ("Bounding box", f"{min_lat:.5f}, {min_lon:.5f} to {max_lat:.5f}, {max_lon:.5f}"),
            ("Extent", f"{extent_m / 1000:.2f} km"),
            ("Timezone", str(getattr(tz, "key", tz))),
        ]
    )
    coverage = []
    for provider in _PROVIDERS:
        try:
            check_coverage(provider, (min_lat, min_lon, max_lat, max_lon))
            coverage.append(f"{provider} yes")
        except ProviderError:
            coverage.append(f"{provider} no")
    rows.append(("Provider coverage", ", ".join(coverage)))
    rows.append(("Automatic camera range", f"{auto_range_m(extent_m):.0f} m"))
    if photos is not None:
        rows.extend(_photo_rows(photos, track, tz, cfg))
    return rows


def _photo_rows(folder: Path, track: Any, tz: Any, cfg: AppConfig) -> list[tuple[str, str]]:
    paths = find_photos(folder)
    metas = []
    for path in paths:
        try:
            metas.append(read_photo_meta(path))
        except (OSError, ValueError):
            continue
    placed = match_photos(metas, track, tz, cfg.photos)
    by_gps = sum(1 for photo in placed if photo.match == "gps")
    by_time = sum(1 for photo in placed if photo.match == "time")
    return [
        ("Photos found", str(len(paths))),
        ("Matched by GPS", str(by_gps)),
        ("Matched by time", str(by_time)),
        ("Not placed", str(len(paths) - len(placed))),
    ]


@app.command()
def info(
    ctx: typer.Context,
    gpx: Annotated[Path, typer.Argument(help="GPX track file.")],
    photos: _PhotosOpt = None,
) -> None:
    """Describe a GPX track (no rendering, no network)."""
    with _friendly_errors(_verbose(ctx)), _quiet_info_logs(ctx):
        rows = _info_rows(gpx, photos)
    table = Table(title=f"{escape(gpx.name)}", show_header=False, title_justify="left")
    table.add_column(style="bold")
    table.add_column()
    for label, value in rows:
        table.add_row(label, escape(value))
    _CONSOLE.print(table)


# ---------------------------------------------------------------- compose
@app.command()
def compose(
    ctx: typer.Context,
    run_dir: Annotated[Path, typer.Argument(help="Run directory created by render.")],
    output: _OutputOpt = None,
    config: _ConfigOpt = None,
    set_: _SetOpt = None,
    no_hud: Annotated[bool, typer.Option("--no-hud", help="Encode the raw frames without the HUD.")] = False,
) -> None:
    """Re-encode a finished run with changed HUD or encoding settings (no re-render)."""
    with _friendly_errors(_verbose(ctx)):
        cfg: AppConfig | None = None
        if config is not None or set_ or no_hud:
            manifest = workdir.read_manifest(workdir.paths_for_root(run_dir))
            if not manifest:
                raise PipelineError(f"not a gpxflyover run directory: {run_dir}")
            data: dict[str, Any] = dict(manifest.get("config") or {})
            if config is not None:
                loaded = yaml.safe_load(Path(config).read_text(encoding="utf-8")) or {}
                if not isinstance(loaded, dict):
                    raise ValueError(f"config file {config} must contain a mapping at the top level")
                data = deep_merge(data, loaded)
            try:
                data = deep_merge(data, parse_set_options(set_ or []))
            except ValueError as exc:
                raise typer.BadParameter(str(exc), param_hint="'--set'") from None
            if no_hud:
                data = deep_merge(data, {"hud": {"enabled": False}})
            cfg = AppConfig.model_validate(data)
        out_path = output or Path(f"{run_dir.name}.mp4")
        try:
            with _progress_bars() as on_progress:
                pipeline.recompose(run_dir, out_path, cfg, on_progress=on_progress)
        except KeyboardInterrupt:
            _ERR_CONSOLE.print("interrupted")
            raise typer.Exit(_INTERRUPTED_EXIT) from None
        encoder = workdir.read_manifest(workdir.paths_for_root(run_dir)).get("encoder")
        _CONSOLE.print(f"wrote {escape(str(out_path))}" + (f" with {escape(str(encoder))}" if encoder else ""))


# ---------------------------------------------------------------- doctor
@dataclass(frozen=True, slots=True)
class _Check:
    status: Literal["ok", "warn", "fail"]
    name: str
    detail: str
    blocking: bool = False  # a fail here makes doctor exit 1


_WEBGL_JS = """() => {
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl2');
  if (!gl) return null;
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    vendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
    renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
  };
}"""


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0] if text.strip() else ""


def _check_python() -> _Check:
    return _Check("ok", "Python and gpxflyover", f"Python {sys.version.split()[0]}, gpxflyover {__version__}")


def _check_ffmpeg() -> list[_Check]:
    try:
        exe = ffmpeg_exe()
        version = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=20, check=False)
        encoders = subprocess.run(
            [exe, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20, check=False
        )
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        return [_Check("fail", "ffmpeg", f"not usable: {exc}", blocking=True)]
    if encoders.returncode != 0:
        return [_Check("fail", "ffmpeg", f"{exe} -encoders failed: {_first_line(encoders.stderr)}", blocking=True)]
    checks = [_Check("ok", "ffmpeg", f"{exe}: {_first_line(version.stdout or version.stderr)}")]
    return checks + [_check_codec(exe, codec) for codec in encoder_mod.CODECS]


def _check_codec(exe: str, codec: str) -> _Check:
    """Which encoders a codec has here; h264 must have one. The hardware encoder is test-encoded."""
    names = encoder_mod.available_encoders(exe)
    software = encoder_mod.SOFTWARE_ENCODERS[codec]
    hardware = encoder_mod.hardware_encoder(codec, exe=exe)
    found = []
    if hardware is not None:
        found.append(f"{hardware.name} (hardware, preferred)")
    if software in names:
        found.append(f"{software} (software)")
    if found:
        return _Check("ok", f"ffmpeg codec {codec}", ", ".join(found), blocking=codec == "h264")
    if codec == "h264":
        return _Check("fail", "ffmpeg codec h264", f"no H.264 encoder: {software} is missing", blocking=True)
    return _Check("warn", f"ffmpeg codec {codec}", f"not available ({software} is missing; optional)")


def _check_browser(cfg: AppConfig) -> _Check:
    try:
        from playwright.sync_api import sync_playwright  # imported only here: keeps the CLI fast
    except ImportError:
        return _Check("fail", "Browser (Chromium)", "playwright is not installed", blocking=True)
    launch: dict[str, Any] = {"headless": cfg.renderer.headless, "args": list(cfg.renderer.browser_args)}
    if cfg.renderer.browser_channel != "default":
        launch["channel"] = cfg.renderer.browser_channel
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**launch)
            try:
                page = browser.new_page()
                info = page.evaluate(_WEBGL_JS)
            finally:
                browser.close()
    except Exception as exc:  # any launch failure is reported, not raised
        return _Check(
            "fail",
            "Browser (Chromium)",
            f"launch failed ({_first_line(str(exc))}); hint: uv run playwright install chromium",
            blocking=True,
        )
    if not info:
        return _Check("fail", "Browser (Chromium)", "WebGL 2 is unavailable", blocking=True)
    renderer_name = str(info.get("renderer") or "unknown")
    vendor = str(info.get("vendor") or "unknown")
    detail = f"WebGL {vendor} / {renderer_name}"
    if "swiftshader" in renderer_name.lower():
        return _Check("warn", "Browser (Chromium)", f"{detail}: software rendering, about 15x slower")
    return _Check("ok", "Browser (Chromium)", detail, blocking=True)


def _check_tokens(cfg: AppConfig) -> list[_Check]:
    renderer = cfg.renderer
    needs_ion = renderer.provider == "cesium" or (
        renderer.provider == "google3d" and renderer.google_tiles_via == "ion"
    )
    needs_key = renderer.provider == "google3d" and renderer.google_tiles_via == "key"
    checks: list[_Check] = []
    for name, needed in (("CESIUM_ION_TOKEN", needs_ion), ("GOOGLE_MAPS_API_KEY", needs_key)):
        present = bool((os.environ.get(name) or "").strip())  # the value itself is never shown
        if present:
            checks.append(_Check("ok", name, "set"))
        elif needed:
            checks.append(_Check("warn", name, f"missing (needed by provider {renderer.provider})"))
        else:
            checks.append(_Check("ok", name, "missing (not needed by this provider)"))
    return checks


def _swissimage_tile_url(lat: float = 47.37, lon: float = 8.54, zoom: int = 10) -> str:
    n = 2**zoom
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return f"https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.swissimage/default/current/3857/{zoom}/{x}/{y}.jpeg"


def _http_probe(url: str, *, any_status: bool = False) -> str:
    """GET the URL with a 5 s timeout; returns "" on success, else a short reason.

    With any_status, every HTTP answer counts as success: API roots answer 401 or 405 to a GET without a token,
    which still proves the server is reachable (G4: api.cesium.com answers 405).
    """
    request = urllib.request.Request(url, headers={"User-Agent": f"gpxflyover/{__version__}"}, method="GET")
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        with urllib.request.urlopen(request, timeout=5, context=context) as response:
            response.read(1)
    except urllib.error.HTTPError as exc:
        return "" if any_status else f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return _first_line(str(reason)) or type(exc).__name__
    return ""


def _check_network(cfg: AppConfig) -> list[_Check]:
    # (name, url, any HTTP answer counts as reachable, optional: a failure is a warning, not a fail)
    targets = [
        (
            "Network: CesiumJS",
            f"https://cesium.com/downloads/cesiumjs/releases/{cfg.renderer.cesium_version}/Build/Cesium/Cesium.js",
            False,
            False,
        ),
        ("Network: Cesium ion", "https://api.cesium.com/", True, False),
        ("Network: swisstopo layer", "https://3d.geo.admin.ch/ch.swisstopo.terrain.3d/v1/layer.json", False, False),
        ("Network: SWISSIMAGE tile", _swissimage_tile_url(), False, False),
        ("Network: Overpass", urllib.parse.urljoin(cfg.labels.overpass_url, "status"), False, True),
    ]
    checks = []
    for name, url, any_status, optional in targets:
        problem = _http_probe(url, any_status=any_status)
        if not problem:
            checks.append(_Check("ok", name, "reachable"))
        elif optional:  # labels are optional: a render without Overpass continues without place labels
            checks.append(_Check("warn", name, f"unreachable: {problem}; renders continue without place labels"))
        else:
            checks.append(_Check("fail", name, f"unreachable: {problem}"))
    return checks


def _check_fonts(cfg: AppConfig) -> _Check:
    regular, bold = resolve_font_paths(cfg.hud.font_regular, cfg.hud.font_bold)
    if regular is not None and bold is not None:
        return _Check("ok", "HUD fonts", f"{regular.name}, {bold.name}")
    return _Check(
        "warn",
        "HUD fonts",
        "not found; the HUD falls back to Pillow's default font (set hud.font_regular / hud.font_bold)",
    )


_QUOTA_NOTE = _Check(
    "warn",
    "Google 3D Tiles quota",
    "each google3d render starts one session, counted against the Cesium ion or Google Maps Platform quota "
    "of the account (limits differ by plan)",
)

_SYMBOLS = {"ok": "[green]✓[/green]", "warn": "[yellow]![/yellow]", "fail": "[red]✗[/red]"}


@app.command()
def doctor(
    ctx: typer.Context,
    provider: _ProviderOpt = None,
    no_browser: Annotated[bool, typer.Option("--no-browser", help="Skip the Chromium and WebGL check.")] = False,
    no_network: Annotated[bool, typer.Option("--no-network", help="Skip the network reachability checks.")] = False,
) -> None:
    """Check the installation: ffmpeg, browser and WebGL, tokens, network, fonts."""
    with _friendly_errors(_verbose(ctx)):
        load_dotenv(Path.cwd() / ".env")
        cfg = load_config(overrides={"renderer": {"provider": provider}} if provider else None)
        checks: list[_Check] = [_check_python()]
        checks.extend(_check_ffmpeg())
        if not no_browser:
            checks.append(_check_browser(cfg))
        checks.extend(_check_tokens(cfg))
        if not no_network:
            checks.extend(_check_network(cfg))
        checks.append(_check_fonts(cfg))
        checks.append(_QUOTA_NOTE)

    table = Table(title="gpxflyover doctor", show_header=True, title_justify="left")
    table.add_column("", justify="center")
    table.add_column("Check", style="bold")
    table.add_column("Result")
    for check in checks:
        table.add_row(_SYMBOLS[check.status], check.name, escape(check.detail))
    _CONSOLE.print(table)
    if any(check.status == "fail" and check.blocking for check in checks):
        raise typer.Exit(1)


# ---------------------------------------------------------------- entry point
def main() -> None:
    """Console-script entry point: configure logging, run app()."""
    _configure_logging()
    app()
