"""Tests for the Flask HTTP interface built by shortener.app.create_app."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from flask import Flask
from flask.testing import FlaskClient
from werkzeug.test import TestResponse, run_wsgi_app

from shortener.app import create_app

VALID_URL = "https://example.com/path?query=1#frag"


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


class ApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "urls.db"

    def _client(self, *, capacity: int = 10_000) -> FlaskClient:
        app = create_app(self.path, capacity=capacity)
        return app.test_client()

    def _post_url(self, client: FlaskClient, url: str) -> TestResponse:
        return client.post("/", json={"url": url})

    def _create(self, client: FlaskClient, url: str = VALID_URL) -> str:
        response = self._post_url(client, url)
        self.assertEqual(response.status_code, 201)
        code: str = response.get_json()["code"]
        self.assertRegex(code, r"^[A-Za-z0-9_-]{12}$")
        return code

    def test_create_and_redirect_success(self) -> None:
        client = self._client()
        code = self._create(client)
        response = client.get(f"/{code}")
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers["Location"], VALID_URL)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_stats_counts_redirects_but_not_head_or_stats(self) -> None:
        client = self._client()
        code = self._create(client)
        self.assertEqual(client.get(f"/{code}/stats").get_json(), {"count": 0})
        client.head(f"/{code}")
        self.assertEqual(client.get(f"/{code}/stats").get_json(), {"count": 0})
        client.get(f"/{code}")
        client.get(f"/{code}")
        self.assertEqual(client.get(f"/{code}/stats").get_json(), {"count": 2})
        # Reading stats itself never increments.
        self.assertEqual(client.get(f"/{code}/stats").get_json(), {"count": 2})

    def test_head_redirects_without_increment(self) -> None:
        client = self._client()
        code = self._create(client)
        response = client.head(f"/{code}")
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers["Location"], VALID_URL)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(client.get(f"/{code}/stats").get_json(), {"count": 0})

    def test_encoded_non_ascii_url_accepted(self) -> None:
        client = self._client()
        url = "https://example.com/%E2%82%AC%20%E2%82%AC"
        response = self._post_url(client, url)
        self.assertEqual(response.status_code, 201)
        code = response.get_json()["code"]
        self.assertEqual(client.get(f"/{code}").headers["Location"], url)

    def test_malformed_json_is_400(self) -> None:
        client = self._client()
        response = client.post("/", data="{not json", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {"error": "bad request"})

    def test_schema_violations_are_400(self) -> None:
        client = self._client()
        bodies = [
            {},
            {"url": VALID_URL, "extra": 1},
            {"url": 123},
            {"url": None},
            [VALID_URL],
            json.dumps(VALID_URL),
            "null",
        ]
        for body in bodies:
            data = body if isinstance(body, str) else json.dumps(body)
            with self.subTest(body=body):
                response = client.post("/", data=data, content_type="application/json")
                self.assertEqual(response.status_code, 400)

    def test_invalid_urls_are_400(self) -> None:
        client = self._client()
        invalid = [
            "",  # empty
            "/relative/path",  # not absolute
            "ftp://example.com/file",  # wrong scheme
            "javascript:alert(1)",  # wrong scheme
            "http://",  # no host
            "http://user:pass@example.com/",  # userinfo
            "http://example.com\t/path",  # whitespace/control
            "http://exam ple.com/",  # space in host
            "http://example.com\\@evil.example.com/",  # backslash
            "http://example.com/%zz",  # malformed percent escape
            "http://example.com/%2",  # truncated percent escape
            "http://example.com:99999/",  # port out of range
            "http://example.com:abc/",  # non-numeric port
            "http://example.com:0/",  # port zero
            "http://-bad.example.com/",  # label starts with hyphen
            "http://bad_label.example.com/",  # underscore in host
            "http://example.com..com/",  # empty label
            "http://example.com./",  # trailing dot
            "http://localhost/",  # local name
            "http://mybox.local/",  # mDNS name
            "http://router.internal/",  # internal name
            "http://127.0.0.1/",  # loopback literal
            "http://10.0.0.5/",  # private literal
            "http://169.254.1.1/",  # link-local literal
            "http://192.168.1.1/",  # private literal
            "http://[::1]/",  # IPv6 loopback
            "http://[fc00::1]/",  # IPv6 unique-local
            "http://[fe80::1]/",  # IPv6 link-local
            "http://127.1/",  # ambiguous numeric shorthand
            "http://2130706433/",  # decimal integer shorthand
            "http://0x7f.0.0.1/",  # hex label shorthand
            "http://0177.0.0.1/",  # octal shorthand
            "https://exämple.com/",  # raw non-ASCII
            "http://example.com/\x00",  # NUL control character
            "https://example.com/" + "a" * 2048,  # over 2048 chars
        ]
        for url in invalid:
            with self.subTest(url=url):
                response = self._post_url(client, url)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.get_json(), {"error": "bad request"})

    def test_unsupported_content_type_is_415(self) -> None:
        client = self._client()
        response = client.post("/", data=json.dumps({"url": VALID_URL}))
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.get_json(), {"error": "unsupported media type"})

    def test_oversized_body_is_413(self) -> None:
        client = self._client()
        big = "https://example.com/" + "a" * (8 * 1024)
        response = client.post("/", data=json.dumps({"url": big}), content_type="application/json")
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.get_json(), {"error": "request entity too large"})
        # Exactly at the 8 KiB limit passes the size gate (and fails URL
        # validation here because the value is not an absolute URI).
        body = '{"url":"' + "a" * (8 * 1024 - 10) + '"}'
        self.assertEqual(len(body), 8 * 1024)
        response = client.post("/", data=body, content_type="application/json")
        self.assertEqual(response.status_code, 400)

    def test_unknown_and_malformed_codes_are_404(self) -> None:
        client = self._client()
        self._create(client)
        for code in ["AAAAAAAAAAA", "a" * 11, "a" * 13, "has space12", "a/b/cdefghij"]:
            with self.subTest(code=code):
                self.assertEqual(client.get(f"/{code}").status_code, 404)
                self.assertEqual(client.head(f"/{code}").status_code, 404)
                self.assertEqual(client.get(f"/{code}/stats").status_code, 404)

    def test_error_responses_are_json_and_uncached(self) -> None:
        client = self._client()
        response = client.get("/AAAAAAAAAAA")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json(), {"error": "not found"})
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn("detail", response.get_json())

    def test_method_semantics_keep_allow_header(self) -> None:
        client = self._client()
        code = self._create(client)
        for method, path in [
            ("delete", "/"),
            ("put", "/"),
            ("post", f"/{code}"),
            ("delete", f"/{code}"),
            ("post", f"/{code}/stats"),
        ]:
            with self.subTest(method=method, path=path):
                response = getattr(client, method)(path)
                self.assertEqual(response.status_code, 405)
                self.assertIn("Allow", response.headers)
                self.assertEqual(response.get_json(), {"error": "method not allowed"})

    def test_full_store_is_503(self) -> None:
        client = self._client(capacity=1)
        self._create(client)
        response = self._post_url(client, "https://example.org/second")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"error": "service unavailable"})

    def test_schema_initialized_at_startup(self) -> None:
        # create_app alone must create the database and its schema.
        create_app(self.path)
        self.assertTrue(self.path.exists())

    def test_public_ip_literals_are_accepted(self) -> None:
        client = self._client()
        for url in ("http://8.8.8.8/", "https://[2001:4860:4860::8888]/"):
            with self.subTest(url=url):
                response = self._post_url(client, url)
                self.assertEqual(response.status_code, 201)
                code = response.get_json()["code"]
                self.assertEqual(client.get(f"/{code}").headers["Location"], url)

    def test_non_global_and_scoped_ipv6_literals_are_rejected(self) -> None:
        client = self._client()
        invalid = [
            "http://[fe80::1%eth0]/",  # scoped (zone index) literal
            "http://[2001:4860:4860::8888%25eth0]/",  # encoded zone on a global address
            "http://[ff02::1]/",  # IPv6 multicast
            "http://224.0.0.1/",  # IPv4 multicast
            "http://[::ffff:127.0.0.1]/",  # IPv4-mapped loopback
        ]
        for url in invalid:
            with self.subTest(url=url):
                self.assertEqual(self._post_url(client, url).status_code, 400)

    def test_at_sign_is_valid_outside_the_authority(self) -> None:
        client = self._client()
        for url in (
            "https://example.com/mailto:someone@example.org",
            "https://example.com/?email=someone@example.org",
            "https://example.com/page#note@home",
        ):
            with self.subTest(url=url):
                response = self._post_url(client, url)
                self.assertEqual(response.status_code, 201)
                code = response.get_json()["code"]
                self.assertEqual(client.get(f"/{code}").headers["Location"], url)
        for url in (
            "https://someone@example.org/",
            "https://someone:secret@example.org/",
        ):
            with self.subTest(url=url):
                self.assertEqual(self._post_url(client, url).status_code, 400)

    def test_forbidden_component_characters_are_rejected(self) -> None:
        client = self._client()
        for url in (
            'https://example.com/"quoted"/',
            "https://example.com/{brace}",
            "https://example.com/a|b",
            "https://example.com/a^b",
            "https://example.com/a`b",
            "https://example.com/a[1]",  # brackets only valid for IPv6 in authority
            "https://example.com/?q={x}",
        ):
            with self.subTest(url=url):
                self.assertEqual(self._post_url(client, url).status_code, 400)

    def test_single_label_numeric_and_empty_port_hosts_are_rejected(self) -> None:
        client = self._client()
        for url in (
            "http://intranet/",  # single-label local shorthand
            "http://example.com:/",  # empty explicit port
            "https://[2001:4860:4860::8888]:/",  # empty explicit port on IPv6
            "http://example.80/",  # last label is numeric, IPv4-lookalike
        ):
            with self.subTest(url=url):
                self.assertEqual(self._post_url(client, url).status_code, 400)

    def test_over_nested_json_is_400(self) -> None:
        client = self._client()
        bodies = [
            "[" * 4000 + "]" * 4000,  # 8000 bytes, far past the recursion limit
            '{"a":' * 1300 + "1" + "}" * 1300,  # deeply nested object
        ]
        for body in bodies:
            with self.subTest(depth=len(body)):
                response = client.post("/", data=body, content_type="application/json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.get_json(), {"error": "bad request"})

    def _raw_post(self, app: Flask, body: bytes) -> tuple[str, int]:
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
        _, status, _ = run_wsgi_app(app, environ, buffered=True)
        return status, stream.bytes_read

    def test_oversized_chunked_body_is_413_with_bounded_read(self) -> None:
        app = create_app(self.path)
        # A 1 MiB body with no Content-Length must still be rejected, and the
        # server must stop reading after at most MAX_CONTENT_LENGTH bytes.
        status, bytes_read = self._raw_post(app, b"x" * (1024 * 1024))
        self.assertTrue(status.startswith("413"), status)
        self.assertLessEqual(bytes_read, 8 * 1024 + 1)

    def test_chunked_body_without_content_length_is_parsed(self) -> None:
        app = create_app(self.path)
        body = json.dumps({"url": VALID_URL}).encode()
        status, _ = self._raw_post(app, body)
        self.assertTrue(status.startswith("201"), status)


if __name__ == "__main__":
    unittest.main()
