"""Opt-in Swagger UI page and OpenAPI spec for the shortener API.

Registered only when ``create_app(..., enable_docs=True)`` is used. The UI
assets come from the installed flask-swagger-ui package (served locally from
a fixed allowlist of file names); no external URLs are involved.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
from typing import Any

from flask import Flask, Blueprint, Response, jsonify, send_from_directory

# The bootstrapping script is static, so its hash can be baked into the CSP
# instead of loosening script-src with 'unsafe-inline'.
_BOOTSTRAP_JS = """
window.addEventListener('load', function () {
  window.ui = SwaggerUIBundle({
    dom_id: '#swagger-ui',
    url: '../openapi.json',
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
    deepLinking: true,
    queryConfigEnabled: false,
    persistAuthorization: false,
    validatorUrl: null
  });
});
"""
_SCRIPT_HASH = (
    "'sha256-"
    + base64.b64encode(hashlib.sha256(_BOOTSTRAP_JS.encode("utf-8")).digest()).decode("ascii")
    + "'"
)
_CSP = (
    "default-src 'none'; "
    "script-src 'self' " + _SCRIPT_HASH + "; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'none'"
)

# Literal allowlist of package asset file names; nothing is ever built from
# request input. The Swagger UI OAuth redirect page is deliberately absent
# because the spec defines no OAuth flows.
_ASSETS: dict[str, str] = {
    "swagger-ui-bundle.js": "text/javascript",
    "swagger-ui-standalone-preset.js": "text/javascript",
    "swagger-ui.css": "text/css",
    "favicon-16x16.png": "image/png",
    "favicon-32x32.png": "image/png",
    "LICENSE": "text/plain",
}

_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>URL shortener API - Swagger UI</title>
<link rel="stylesheet" href="./swagger-ui.css">
<link rel="icon" type="image/png" href="./favicon-32x32.png" sizes="32x32">
<link rel="icon" type="image/png" href="./favicon-16x16.png" sizes="16x16">
</head>
<body>
<div id="swagger-ui"></div>
<script src="./swagger-ui-bundle.js"></script>
<script src="./swagger-ui-standalone-preset.js"></script>
<script>__BOOTSTRAP__</script>
</body>
</html>
"""

_INFO_AUTH_NOTE = " POST / requires an Authorization: Bearer header on this deployment."
_POST_AUTH_NOTE = (
    " This operation requires an Authorization: Bearer header; absent, malformed,"
    " or mismatched credentials are rejected before the body is read."
)
_BEARER_SCHEME: dict[str, Any] = {
    "type": "http",
    "scheme": "bearer",
    "description": "Required on POST /. The token is configured out of band and never part of this document.",
}
_UNAUTHORIZED_RESPONSE: dict[str, Any] = {
    "description": "Missing, malformed, or mismatched bearer credentials; the response carries a WWW-Authenticate: Bearer header.",
    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
}


def _dist_dir() -> Path:
    # Locate the package without importing it, so no untyped module is pulled
    # into the type-checked tree.
    spec = importlib.util.find_spec("flask_swagger_ui")
    if spec is None or spec.origin is None:
        raise RuntimeError("flask-swagger-ui is not installed")
    return Path(spec.origin).parent / "dist"


def register_docs(app: Flask, *, creation_token_configured: bool) -> Blueprint:
    """Add the docs page, spec, and asset routes to `app` and return the blueprint."""
    docs = Blueprint("docs", __name__)

    # Swagger should only offer an auth prompt when creation requires a token.
    spec: dict[str, Any] = json.loads(
        (Path(__file__).parent / "openapi.json").read_text(encoding="utf-8")
    )
    if creation_token_configured:
        spec["info"]["description"] += _INFO_AUTH_NOTE
        post = spec["paths"]["/"]["post"]
        post["description"] += _POST_AUTH_NOTE
        post["security"] = [{"bearerAuth": []}]
        post["responses"]["401"] = _UNAUTHORIZED_RESPONSE
        spec["components"]["securitySchemes"] = {"bearerAuth": _BEARER_SCHEME}

    # Relative asset and spec URLs resolve identically under /api/docs/
    # (proxied) and directly at /docs/ in Flask. The slash-less form
    # redirects to the slash form so those relative URLs always resolve
    # against the /docs/ directory, deliberately and without ambiguity.
    page = _PAGE.replace("__BOOTSTRAP__", _BOOTSTRAP_JS)

    @docs.route("/docs")
    def docs_index() -> Response:
        # A relative Location keeps the redirect working under the /api
        # proxy prefix as well as directly in Flask.
        return Response(status=308, headers={"Location": "docs/"})

    @docs.route("/docs/")
    def docs_page() -> Response:
        return Response(page, mimetype="text/html", headers={"Content-Security-Policy": _CSP})

    @docs.route("/openapi.json")
    def openapi_spec() -> Response:
        return jsonify(spec)

    @docs.route("/docs/<name>")
    def docs_asset(name: str) -> Response | tuple[Response, int]:
        mimetype = _ASSETS.get(name)
        if mimetype is None:
            return jsonify({"error": "not found"}), 404
        return send_from_directory(_dist_dir(), name, mimetype=mimetype)

    app.register_blueprint(docs)
    return docs
