"""Tests for bearer-token authentication in shortener.app.create_app."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from flask.testing import FlaskClient

from shortener.app import create_app
from tests.http_helpers import _raw_post

VALID_URL = "https://example.com/path?query=1#frag"
# Obviously fake credential for auth tests, not a real secret.
FAKE_TOKEN = "dummy-creation-token-0123456789abcdefghijklmnopqrstuvwxyz"


class AuthTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "urls.db"

    def _client(self, *, capacity: int = 10_000, creation_token: str | None = None) -> FlaskClient:
        app = create_app(self.path, capacity=capacity, creation_token=creation_token)
        return app.test_client()

    def test_startup_rejects_invalid_creation_tokens(self) -> None:
        invalid = [
            "",  # empty
            "a" * 31,  # one char below the minimum
            "a" * 129,  # one char above the maximum
            "a" * 32 + "!",  # character outside the URL-safe set
            "a" * 31 + " ",  # space
            "a" * 16 + "é" * 16,  # non-ASCII
        ]
        for token in invalid:
            with self.subTest(token=repr(token)):
                with self.assertRaises(ValueError) as ctx:
                    create_app(self.path, creation_token=token)
                if token:
                    # The startup error must never reflect the token.
                    # (An empty token is a substring of every message.)
                    self.assertNotIn(token, str(ctx.exception))

    def test_boundary_length_tokens_are_accepted(self) -> None:
        for token in ("a" * 32, "b" * 128):
            with self.subTest(length=len(token)):
                client = self._client(creation_token=token)
                response = client.post(
                    "/", json={"url": VALID_URL}, headers={"Authorization": f"Bearer {token}"}
                )
                self.assertEqual(response.status_code, 201)

    def test_valid_token_allows_creation_and_leaves_reads_public(self) -> None:
        client = self._client(creation_token=FAKE_TOKEN)
        response = client.post(
            "/", json={"url": VALID_URL}, headers={"Authorization": f"Bearer {FAKE_TOKEN}"}
        )
        self.assertEqual(response.status_code, 201)
        code = response.get_json()["code"]
        # Redirects, HEAD, and stats stay public even with a token configured.
        self.assertEqual(client.get(f"/{code}").status_code, 308)
        self.assertEqual(client.head(f"/{code}").status_code, 308)
        self.assertEqual(client.get(f"/{code}/stats").get_json(), {"count": 1})

    def test_bearer_scheme_is_case_insensitive(self) -> None:
        client = self._client(creation_token=FAKE_TOKEN)
        for scheme in ("bearer", "BEARER", "BeArEr"):
            with self.subTest(scheme=scheme):
                response = client.post(
                    "/",
                    json={"url": VALID_URL},
                    headers={"Authorization": f"{scheme} {FAKE_TOKEN}"},
                )
                self.assertEqual(response.status_code, 201)

    def test_unauthorized_creation_is_401_with_bearer_challenge(self) -> None:
        client = self._client(creation_token=FAKE_TOKEN)
        same_length_wrong = "z" * len(FAKE_TOKEN)
        headers = [
            {},  # absent
            {"Authorization": ""},  # empty
            {"Authorization": FAKE_TOKEN},  # no scheme
            {"Authorization": "Bearer"},  # scheme without credentials
            {"Authorization": f"Bearer{FAKE_TOKEN}"},  # no space after the scheme
            {"Authorization": f"Basic {FAKE_TOKEN}"},  # wrong scheme
            {"Authorization": f"Bearer {same_length_wrong}"},  # mismatched token
            {"Authorization": f"Bearer {FAKE_TOKEN[:-1]}"},  # token one char shorter
            {"Authorization": f"Bearer {FAKE_TOKEN}, Bearer {FAKE_TOKEN}"},  # combined duplicates
            {"Authorization": f"Bearer {FAKE_TOKEN},{FAKE_TOKEN}"},  # combined, no space
            {"Authorization": "Bearer " + "é" * len(FAKE_TOKEN)},  # non-ASCII credentials
        ]
        for extra in headers:
            with self.subTest(headers=extra):
                response = client.post(
                    "/",
                    data=json.dumps({"url": VALID_URL}),
                    content_type="application/json",
                    headers=extra,
                )
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.get_json(), {"error": "unauthorized"})
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                # The configured token must never be reflected in a response.
                self.assertNotIn(FAKE_TOKEN, response.get_data(as_text=True))

    def test_auth_is_checked_before_reading_the_body(self) -> None:
        client = self._client(creation_token=FAKE_TOKEN)
        # Without credentials even an oversized body or a wrong content type
        # must give 401, not 413 or 415.
        big = json.dumps({"url": "https://example.com/" + "a" * (8 * 1024)})
        self.assertEqual(
            client.post("/", data=big, content_type="application/json").status_code, 401
        )
        self.assertEqual(client.post("/", data=json.dumps({"url": VALID_URL})).status_code, 401)

    def test_unauthorized_request_does_not_read_the_body(self) -> None:
        app = create_app(self.path, creation_token=FAKE_TOKEN)
        status, bytes_read = _raw_post(
            app,
            b"x" * (1024 * 1024),
            extra_environ={"HTTP_AUTHORIZATION": "Bearer nope"},
        )
        self.assertTrue(status.startswith("401"), status)
        self.assertEqual(bytes_read, 0)


if __name__ == "__main__":
    unittest.main()
