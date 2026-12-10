"""Production WSGI entry point served by Gunicorn in the deployment.

Configuration comes from the environment and the Docker secret file only;
the creation token is never read from an environment variable.

- ``ENABLE_DOCS``: exactly ``true`` serves the Swagger UI;
  every other value, including unset, leaves the docs disabled.
- ``ALLOW_ANONYMOUS_CREATION``: exactly ``true`` removes the bearer-token
  requirement from ``POST /``; every other value keeps the token mandatory.
- ``/run/secrets/creation_token``: the bearer token protecting ``POST /``.

All startup failures are raised as generic errors that never include the
secret's contents.
"""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask

from shortener.app import create_app

# Fixed locations inside the deployment image. The SQLite file lives on the
# persistent volume mounted at /data, which the image owns for the
# unprivileged runtime user so a fresh volume bootstraps successfully.
_DB_PATH = Path("/data/urls.db")
_TOKEN_SECRET_PATH = Path("/run/secrets/creation_token")

# Bounded read for the secret file: well above the maximum accepted token
# length (128 characters) plus surrounding whitespace, so an unexpectedly
# huge file is rejected instead of being read into memory.
_MAX_TOKEN_FILE_BYTES = 256


def _flag(name: str) -> bool:
    """True only when the environment variable is exactly "true"."""
    return os.environ.get(name, "false") == "true"


def _creation_token() -> str | None:
    """Read the creation-token secret, or None when creation is open."""
    if _flag("ALLOW_ANONYMOUS_CREATION"):
        return None
    try:
        with _TOKEN_SECRET_PATH.open("rb") as secret:
            raw = secret.read(_MAX_TOKEN_FILE_BYTES + 1)
    except OSError:
        # Generic message only: startup failures must not leak secret
        # material or reflect file contents.
        raise RuntimeError(
            "creation token secret is required; mount it at /run/secrets/creation_token"
        ) from None
    if len(raw) > _MAX_TOKEN_FILE_BYTES:
        raise RuntimeError("creation token secret is too large")
    try:
        token = raw.decode("ascii")
    except UnicodeDecodeError:
        raise RuntimeError("creation token secret contains non-ASCII bytes") from None
    token = token.strip()
    if not token:
        raise RuntimeError("creation token secret is empty")
    # The format (32-128 URL-safe characters) is validated by create_app,
    # whose error message is generic and never includes the token.
    return token


def create_production_app() -> Flask:
    """Build the deployment app from the environment and secret file."""
    return create_app(
        _DB_PATH,
        creation_token=_creation_token(),
        enable_docs=_flag("ENABLE_DOCS"),
    )


# Gunicorn loads "shortener.wsgi:app"; the module-level __getattr__ (PEP 562)
# builds it on first access so importing this module for testing has no
# filesystem or environment side effects.
def __getattr__(name: str) -> Flask:
    if name == "app":
        app = create_production_app()
        globals()["app"] = app
        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
