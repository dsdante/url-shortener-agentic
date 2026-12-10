"""Small WSGI helpers shared by the HTTP test modules."""

from __future__ import annotations

import io
from typing import Any

from flask import Flask
from werkzeug.test import run_wsgi_app


class _TrackedStream:
    """A WSGI input stream that counts every byte read from it.

    Only ``read`` is implemented, so werkzeug's LimitedStream uses its
    read path and every consumed byte is counted.
    """

    def __init__(self, data: bytes) -> None:
        self._stream = io.BytesIO(data)
        self.bytes_read = 0

    def read(self, n: int = -1) -> bytes:
        chunk = self._stream.read(n)
        self.bytes_read += len(chunk)
        return chunk


def _raw_post(
    app: Flask,
    body: bytes,
    *,
    extra_environ: dict[str, Any] | None = None,
) -> tuple[str, int]:
    """POST raw bytes with no Content-Length, as a chunked server would."""
    stream = _TrackedStream(body)
    environ: dict[str, Any] = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": "/",
        "SERVER_NAME": "localhost",
        "SERVER_PORT": "80",
        "SERVER_PROTOCOL": "HTTP/1.1",
        "CONTENT_TYPE": "application/json",
        "wsgi.url_scheme": "http",
        "wsgi.input": stream,
        "wsgi.input_terminated": True,
    }
    if extra_environ:
        environ.update(extra_environ)
    _, status, _ = run_wsgi_app(app, environ, buffered=True)
    return status, stream.bytes_read
