"""Static HTTP server for the CesiumJS page (WP-06).

Serves one folder on 127.0.0.1 from a daemon thread so that the browser can load app.js and the
Cesium build from a real http:// origin (file:// pages cannot run ES modules or fetch local JSON).
"""

from __future__ import annotations

import logging
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class _QuietHandler(SimpleHTTPRequestHandler):
    """Request handler that sends access logs to DEBUG instead of stderr."""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - signature of the base class
        logger.debug("static server: %s", format % args)


class StaticServer:
    """Serves a folder on 127.0.0.1 from a daemon thread (ThreadingHTTPServer)."""

    def __init__(self, root: Path, host: str = "127.0.0.1", port: int = 0) -> None:
        """root: folder to serve; host/port: bind address (port 0 = any free port)."""
        self._root = Path(root)
        if not self._root.is_dir():
            raise ValueError(f"static server root is not a directory: {self._root}")
        self._host = host
        self._port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._url: str | None = None

    @property
    def url(self) -> str:  # e.g. "http://127.0.0.1:54321/"
        """Base URL with a trailing slash; available after start()."""
        if self._url is None:
            raise RuntimeError("static server is not started")
        return self._url

    def start(self) -> str:
        """Start serving on a daemon thread. Idempotent; returns the base URL."""
        if self._httpd is not None:
            return self.url
        handler = partial(_QuietHandler, directory=str(self._root))
        httpd = ThreadingHTTPServer((self._host, self._port), handler)
        host, port = httpd.server_address[:2]
        self._httpd = httpd
        self._url = f"http://{host}:{port}/"
        self._thread = threading.Thread(target=httpd.serve_forever, name="gpxfly-static", daemon=True)
        self._thread.start()
        logger.debug("static server started at %s serving %s", self._url, self._root)
        return self._url

    def stop(self) -> None:
        """Stop the server and join its thread. Idempotent."""
        httpd, thread = self._httpd, self._thread
        if httpd is None:
            return
        httpd.shutdown()
        httpd.server_close()
        if thread is not None:
            thread.join(timeout=5.0)
        self._httpd = None
        self._thread = None
        logger.debug("static server stopped")
