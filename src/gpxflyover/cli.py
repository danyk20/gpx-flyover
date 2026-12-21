"""Command-line interface. WP-00 stub: only `version` works; other commands arrive in WP-19."""

from __future__ import annotations

from typing import Any

import typer

from gpxflyover import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def _root() -> None:
    """gpxflyover: turn a GPX track into a 3D flyover MP4."""


@app.command()
def version() -> None:
    """Print the gpxflyover version."""
    typer.echo(__version__)


def parse_set_options(items: list[str]) -> dict[str, Any]:
    """["camera.mode=orbit", "video.fps=24"] -> {"camera": {"mode": "orbit"}, "video": {"fps": 24}}
    (values YAML-parsed)."""
    raise NotImplementedError("WP-19")


def main() -> None:
    """Console-script entry point: configure logging, run app()."""
    app()
