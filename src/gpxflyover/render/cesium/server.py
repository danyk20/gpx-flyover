"""render/cesium/server.py stub (WP-06). Public names and signatures are frozen; see docs/plan/02-module-api.md."""

from __future__ import annotations

from pathlib import Path


class StaticServer:
    """Serves a folder on 127.0.0.1 from a daemon thread (ThreadingHTTPServer)."""

    def __init__(self, root: Path, host: str = "127.0.0.1", port: int = 0) -> None:
        raise NotImplementedError("WP-06")

    @property
    def url(self) -> str:  # e.g. "http://127.0.0.1:54321/"
        raise NotImplementedError("WP-06")

    def start(self) -> str:
        raise NotImplementedError("WP-06")

    def stop(self) -> None:
        raise NotImplementedError("WP-06")
