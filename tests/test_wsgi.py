"""Tests for the production WSGI entry point in shortener.wsgi."""

from __future__ import annotations

import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flask.testing import FlaskClient

import shortener.wsgi

VALID_URL = "https://example.com/path?query=1#frag"
# Obviously fake credential for these tests, not a real secret.
FAKE_TOKEN = "dummy-creation-token-0123456789abcdefghijklmnopqrstuvwxyz"


class WsgiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db_path = Path(self._tmp.name) / "urls.db"
        self.secret_path = Path(self._tmp.name) / "creation_token"
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(shortener.wsgi, "_DB_PATH", self.db_path))
        stack.enter_context(
            mock.patch.object(shortener.wsgi, "_TOKEN_SECRET_PATH", self.secret_path)
        )
        stack.enter_context(mock.patch.dict(os.environ, {}, clear=True))

    def _write_secret(self, content: str | bytes) -> None:
        data = content.encode() if isinstance(content, str) else content
        self.secret_path.write_bytes(data)

    def _client(self) -> FlaskClient:
        return shortener.wsgi.create_production_app().test_client()

    def test_missing_secret_file_fails_with_generic_message(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            self._client()
        self.assertIn("creation token secret is required", str(ctx.exception))

    def test_valid_secret_enforces_bearer_creation(self) -> None:
        self._write_secret(FAKE_TOKEN + "\n")
        client = self._client()
        # Trailing newline is stripped; the token itself works.
        self.assertEqual(client.post("/", json={"url": VALID_URL}).status_code, 401)
        response = client.post(
            "/", json={"url": VALID_URL}, headers={"Authorization": f"Bearer {FAKE_TOKEN}"}
        )
        self.assertEqual(response.status_code, 201)

    def test_oversized_secret_file_is_rejected(self) -> None:
        self._write_secret(FAKE_TOKEN + "x" * 512)
        with self.assertRaises(RuntimeError) as ctx:
            self._client()
        self.assertIn("too large", str(ctx.exception))

    def test_empty_secret_file_is_rejected(self) -> None:
        self._write_secret("   \n")
        with self.assertRaises(RuntimeError) as ctx:
            self._client()
        self.assertIn("empty", str(ctx.exception))

    def test_non_ascii_secret_is_rejected_without_leaking_contents(self) -> None:
        marker = "SECRET-MARKER-do-not-leak"
        self._write_secret(marker + "é" * 32)
        with self.assertRaises(RuntimeError) as ctx:
            self._client()
        self.assertNotIn(marker, str(ctx.exception))

    def test_anonymous_creation_bypasses_the_secret_entirely(self) -> None:
        os.environ["ALLOW_ANONYMOUS_CREATION"] = "true"
        # No secret file exists at all in this mode.
        client = self._client()
        response = client.post("/", json={"url": VALID_URL})
        self.assertEqual(response.status_code, 201)

    def test_docs_disabled_by_default(self) -> None:
        self._write_secret(FAKE_TOKEN)
        self.assertEqual(self._client().get("/docs/").status_code, 404)

    def test_docs_enabled_only_by_exact_true(self) -> None:
        self._write_secret(FAKE_TOKEN)
        for value in ("1", "yes", "on", "false", "TRUE", " true "):
            with self.subTest(value=value):
                os.environ["ENABLE_DOCS"] = value
                self.assertEqual(self._client().get("/docs/").status_code, 404)
        os.environ["ENABLE_DOCS"] = "true"
        self.assertEqual(self._client().get("/docs/").status_code, 200)

    def test_module_app_attribute_is_resolved_lazily(self) -> None:
        # Gunicorn resolves "shortener.wsgi:app" via getattr; importing this
        # module must not build the app eagerly (no secret exists at import).
        self._write_secret(FAKE_TOKEN)
        app = shortener.wsgi.app
        response = app.test_client().post("/", json={"url": VALID_URL})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
