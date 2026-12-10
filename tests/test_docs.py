"""Tests for the opt-in Swagger UI page, OpenAPI spec, and asset routes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from flask.testing import FlaskClient

from shortener.app import create_app

# A valid configured token shape; never a real secret.
TOKEN = "A" * 43

ASSET_PATHS = [
    "/docs/swagger-ui-bundle.js",
    "/docs/swagger-ui-standalone-preset.js",
    "/docs/swagger-ui.css",
    "/docs/favicon-16x16.png",
    "/docs/favicon-32x32.png",
    "/docs/LICENSE",
]


class DocsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "urls.db"

    def _client(self, **kwargs: Any) -> FlaskClient:
        app = create_app(self.path, **kwargs)
        return app.test_client()

    def test_docs_absent_by_default(self) -> None:
        client = self._client()
        for url in ["/docs", "/docs/", "/openapi.json", *ASSET_PATHS]:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 404)

    def test_docs_absent_when_explicitly_disabled(self) -> None:
        client = self._client(enable_docs=False)
        for url in ["/docs", "/docs/", "/openapi.json", *ASSET_PATHS]:
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 404)

    def test_docs_page_served_with_strict_csp(self) -> None:
        client = self._client(enable_docs=True)
        response = client.get("/docs/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/html")
        html = response.get_data(as_text=True)
        self.assertIn("swagger-ui-bundle.js", html)
        self.assertIn("dom_id: '#swagger-ui'", html)
        spec_url = html.split("url: '", 1)[1].split("'", 1)[0]
        self.assertEqual(urljoin("/api/docs/", spec_url), "/api/openapi.json")
        self.assertEqual(client.get(urljoin("/docs/", spec_url)).status_code, 200)
        # No external URLs anywhere in the page.
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        csp = response.headers["Content-Security-Policy"]
        # Scripts restricted to same origin plus the hashed bootstrap only.
        self.assertIn("script-src 'self' 'sha256-", csp)
        self.assertNotIn("script-src 'self' 'unsafe-inline'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("default-src 'none'", csp)

    def test_docs_without_trailing_slash_redirects_deliberately(self) -> None:
        client = self._client(enable_docs=True)
        response = client.get("/docs", follow_redirects=False)
        self.assertEqual(response.status_code, 308)
        # Relative location so the redirect also works under the /api prefix.
        self.assertEqual(response.headers["Location"], "docs/")
        self.assertEqual(client.get("/docs", follow_redirects=True).status_code, 200)

    def test_assets_served_locally_from_package(self) -> None:
        client = self._client(enable_docs=True)
        for url in ASSET_PATHS:
            with self.subTest(url=url):
                response = client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertGreater(len(response.data), 0)
        js = client.get("/docs/swagger-ui-bundle.js")
        self.assertIn("javascript", js.headers["Content-Type"])
        css = client.get("/docs/swagger-ui.css")
        self.assertIn("text/css", css.headers["Content-Type"])

    def test_asset_routes_reject_unknown_names(self) -> None:
        client = self._client(enable_docs=True)
        for url in [
            "/docs/swagger-ui.js",
            "/docs/index.template.html",
            "/docs/oauth2-redirect.html",
            "/docs/nonexistent.js",
            "/docs/../app.py",
            "/docs/%2e%2e%2fapp.py",
        ]:
            with self.subTest(url=url):
                self.assertIn(client.get(url).status_code, (404, 308))

    def test_spec_served_and_describes_api(self) -> None:
        client = self._client(enable_docs=True)
        response = client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        spec = response.get_json()
        self.assertEqual(spec["servers"], [{"url": "/api"}])
        self.assertIn("/", spec["paths"])
        self.assertIn("/{code}", spec["paths"])
        self.assertIn("/{code}/stats", spec["paths"])
        post = spec["paths"]["/"]["post"]
        self.assertIn("201", post["responses"])
        self.assertIn("400", post["responses"])
        self.assertIn("415", post["responses"])
        self.assertIn("413", post["responses"])
        self.assertIn("503", post["responses"])
        self.assertIn("308", spec["paths"]["/{code}"]["get"]["responses"])
        self.assertIn("404", spec["paths"]["/{code}/stats"]["get"]["responses"])
        # Open creation: no security requirement, and no token material.
        self.assertNotIn("security", post)
        self.assertNotIn(TOKEN, response.get_data(as_text=True))

    def test_public_spec_advertises_no_auth_at_all(self) -> None:
        # The public baseline must not show Swagger UI an auth prompt: no
        # bearer scheme, no security requirement, no 401, and no auth prose.
        client = self._client(enable_docs=True)
        response = client.get("/openapi.json")
        spec = response.get_json()
        post = spec["paths"]["/"]["post"]
        self.assertNotIn("security", post)
        self.assertNotIn("401", post["responses"])
        self.assertNotIn("securitySchemes", spec["components"])
        body = response.get_data(as_text=True).lower()
        self.assertNotIn("bearer", body)
        self.assertNotIn("authorization", body)
        self.assertNotIn("security", body)

    def test_spec_requires_bearer_on_creation_only_when_token_configured(self) -> None:
        client = self._client(enable_docs=True, creation_token=TOKEN)
        response = client.get("/openapi.json")
        spec = response.get_json()
        post = spec["paths"]["/"]["post"]
        self.assertEqual(post["security"], [{"bearerAuth": []}])
        scheme = spec["components"]["securitySchemes"]["bearerAuth"]
        self.assertEqual(scheme["scheme"], "bearer")
        self.assertEqual(scheme["type"], "http")
        # The protected variant documents the 401 and the auth behavior.
        unauthorized = post["responses"]["401"]
        self.assertIn("WWW-Authenticate", unauthorized["description"])
        self.assertEqual(
            unauthorized["content"]["application/json"]["schema"],
            {"$ref": "#/components/schemas/Error"},
        )
        self.assertIn("Bearer", spec["info"]["description"])
        self.assertIn("Authorization: Bearer", post["description"])
        # Bearer stays off redirects and stats.
        self.assertNotIn("security", spec["paths"]["/{code}"]["get"])
        self.assertNotIn("security", spec["paths"]["/{code}/stats"]["get"])
        self.assertNotIn("401", spec["paths"]["/{code}"]["get"]["responses"])
        body = response.get_data(as_text=True)
        self.assertNotIn(TOKEN, body)
        self.assertNotIn("A" * 32, body)

    def test_open_creation_spec_has_no_security(self) -> None:
        client = self._client(enable_docs=True)
        spec = client.get("/openapi.json").get_json()
        self.assertNotIn("security", spec["paths"]["/"]["post"])

    def test_spec_is_valid_json_document(self) -> None:
        client = self._client(enable_docs=True)
        spec = json.loads(client.get("/openapi.json").get_data(as_text=True))
        self.assertEqual(spec["openapi"], "3.0.3")
        # Every $ref resolves within the document.
        self._check_refs(spec, spec)

        # The injected protected variant keeps every $ref resolvable too.
        protected = self._client(enable_docs=True, creation_token=TOKEN)
        protected_spec = json.loads(protected.get("/openapi.json").get_data(as_text=True))
        self.assertEqual(protected_spec["openapi"], "3.0.3")
        self._check_refs(protected_spec, protected_spec)

    def _check_refs(self, node: object, root: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "$ref" and isinstance(value, str):
                    self.assertTrue(value.startswith("#/"), value)
                    target: object = root
                    for part in value[2:].split("/"):
                        assert isinstance(target, dict)
                        target = target[part]
                else:
                    self._check_refs(value, root)
        elif isinstance(node, list):
            for item in node:
                self._check_refs(item, root)


if __name__ == "__main__":
    unittest.main()
