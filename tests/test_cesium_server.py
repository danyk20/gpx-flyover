"""Offline tests for the static server that hosts the CesiumJS page (WP-06)."""

from __future__ import annotations

import urllib.request
from pathlib import Path

import pytest

from gpxflyover.render.cesium.server import StaticServer


def test_serves_files_from_root(tmp_path: Path) -> None:
    (tmp_path / "hello.txt").write_text("hello gpxfly", encoding="utf-8")
    server = StaticServer(tmp_path)
    base = server.start()
    try:
        assert base.startswith("http://127.0.0.1:") and base.endswith("/")
        with urllib.request.urlopen(base + "hello.txt", timeout=5) as response:
            assert response.status == 200
            assert response.read() == b"hello gpxfly"
    finally:
        server.stop()


def test_start_is_idempotent_and_stop_twice_is_fine(tmp_path: Path) -> None:
    server = StaticServer(tmp_path)
    first = server.start()
    assert server.start() == first
    server.stop()
    server.stop()


def test_url_requires_start(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        _ = StaticServer(tmp_path).url


def test_missing_file_is_404(tmp_path: Path) -> None:
    server = StaticServer(tmp_path)
    base = server.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as info:
            urllib.request.urlopen(base + "missing.js", timeout=5)
        assert info.value.code == 404
    finally:
        server.stop()


def test_root_must_be_a_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        StaticServer(tmp_path / "does-not-exist")
