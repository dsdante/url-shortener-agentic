"""Flask HTTP interface for the URL shortener."""

from __future__ import annotations

import hmac
import re
from pathlib import Path
from typing import Any

from flask import Flask, Response, g, jsonify, request
from werkzeug.exceptions import HTTPException

from shortener.docs import register_docs
from shortener.store import Store, StoreFull
from shortener.validation import InvalidURL, validate_url

_MAX_BODY_BYTES = 8 * 1024
# Lookups accept both code shapes: new 8-character ASCII alphanumeric codes
# and the already issued 12-character URL-safe codes (token_urlsafe(9)),
# both case-sensitive.
_CODE_RE = re.compile(r"^([A-Za-z0-9]{8}|[A-Za-z0-9_-]{12})$")
# A configured creation token must be 32-128 URL-safe ASCII characters.
_CREATION_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{32,128}")
_STATUS_MESSAGES = {
    400: "bad request",
    401: "unauthorized",
    404: "not found",
    405: "method not allowed",
    413: "request entity too large",
    415: "unsupported media type",
    500: "internal server error",
    503: "service unavailable",
}


def create_app(
    db_path: Path,
    *,
    capacity: int = 10_000,
    creation_token: str | None = None,
    enable_docs: bool = False,
) -> Flask:
    """Build the shortener app backed by the SQLite file at `db_path`.

    With a `creation_token`, `POST /` additionally requires a matching
    `Authorization: Bearer <token>` header; `None` leaves creation open.

    With `enable_docs`, a Swagger UI page is served at `/docs/` (and the
    spec at `/openapi.json`); it is absent otherwise.
    """
    # Validate the token before any side effect; the error message never
    # includes the token itself.
    if creation_token is not None and not _CREATION_TOKEN_RE.fullmatch(creation_token):
        raise ValueError("creation_token must be 32-128 URL-safe ASCII characters")

    app = Flask(__name__)
    app.config["DB_PATH"] = db_path
    app.config["CAPACITY"] = capacity
    # One byte above the documented limit so an oversized body is read in
    # bounded fashion (and detected by the explicit check in the view)
    # instead of being silently truncated to exactly the limit.
    app.config["MAX_CONTENT_LENGTH"] = _MAX_BODY_BYTES + 1

    # Initialize the schema (and validate the arguments) once at startup.
    # Requests open their own connection so none spans requests or threads.
    Store(db_path, capacity=capacity).close()

    def _store() -> Store:
        store: Store | None = g.get("store")
        if store is None:
            store = Store(app.config["DB_PATH"], capacity=app.config["CAPACITY"])
            g.store = store
        return store

    @app.teardown_appcontext
    def _close_store(_exc: BaseException | None) -> None:
        store: Store | None = g.pop("store", None)
        if store is not None:
            store.close()

    @app.after_request
    def _no_store(response: Response) -> Response:
        # Redirects, stats, and errors must never be cached.
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def _handle_http_exception(exc: HTTPException) -> Response:
        status = exc.code if exc.code is not None else 500
        response = _error(status)
        valid_methods = getattr(exc, "valid_methods", None)
        if valid_methods:
            response.headers["Allow"] = ", ".join(sorted(valid_methods))
        return response

    @app.errorhandler(Exception)
    def _handle_unexpected(exc: Exception) -> Response:
        app.logger.exception("unhandled error", exc_info=exc)
        return _error(500)

    def _error(status: int) -> Response:
        # Generic messages only; never expose internal details.
        response = jsonify({"error": _STATUS_MESSAGES.get(status, "error")})
        response.status_code = status
        return response

    def _creation_authorized() -> bool:
        # True when creation is unprotected; otherwise check credentials.
        if creation_token is None:
            return True
        value = request.headers.get("Authorization")
        if value is None:
            return False
        # A comma can never occur in a valid credential, so its presence
        # means combined duplicate headers; fail closed on those.
        if "," in value:
            return False
        scheme, _, credentials = value.partition(" ")
        if scheme.lower() != "bearer" or not credentials:
            return False
        # Constant-time comparison over bytes; non-ASCII credentials simply
        # never match the ASCII token.
        return hmac.compare_digest(credentials.encode("utf-8"), creation_token.encode("ascii"))

    def _redirect_view(code: str) -> Response:
        if not _CODE_RE.fullmatch(code):
            return _error(404)
        store = _store()
        # HEAD must not count as a use, so it looks the URL up without
        # incrementing the hit count.
        url = store.redirect(code) if request.method == "GET" else store.lookup(code)
        if url is None:
            return _error(404)
        return Response(status=308, headers={"Location": url})

    app.add_url_rule("/<code>", "redirect", _redirect_view, methods=["GET", "HEAD"])

    @app.get("/<code>/stats")
    def stats(code: str) -> Response | tuple[Response, int]:
        if not _CODE_RE.fullmatch(code):
            return _error(404)
        count = _store().stats(code)
        if count is None:
            return _error(404)
        return jsonify({"count": count}), 200

    @app.post("/")
    def create() -> Response | tuple[Response, int]:
        # Authenticate before reading or parsing the request body.
        if not _creation_authorized():
            response = _error(401)
            response.headers["WWW-Authenticate"] = "Bearer"
            return response
        if not request.is_json:
            return _error(415)
        # MAX_CONTENT_LENGTH bounds the read itself; the explicit check
        # catches bodies of exactly limit+1 bytes, including bodies without
        # a Content-Length that the stream wrapper truncates at the limit.
        body = request.get_data()
        if len(body) > _MAX_BODY_BYTES:
            return _error(413)
        try:
            payload: Any = app.json.loads(body)
        except (ValueError, RecursionError):
            return _error(400)
        if not isinstance(payload, dict) or set(payload) != {"url"}:
            return _error(400)
        url = payload["url"]
        if not isinstance(url, str):
            return _error(400)
        try:
            validate_url(url)
        except InvalidURL:
            return _error(400)
        try:
            code = _store().create(url)
        except StoreFull:
            return _error(503)
        return jsonify({"code": code}), 201

    if enable_docs:
        register_docs(app, creation_token_configured=creation_token is not None)

    return app
