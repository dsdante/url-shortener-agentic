# URL shortener API

A small Flask service that maps long URLs to 12-character short codes,
redirects to them, and reports usage counts. Codes are URL-safe,
case-sensitive, and generated randomly. Destinations are validated
syntactically but never fetched or resolved.

## Endpoints

### `POST /`

Create a short link. Requires `Content-Type: application/json` and a body
of exactly one member, `url`, holding a string.

```
curl -s -X POST https://host/ -H 'Content-Type: application/json' \
     -d '{"url": "https://example.com/some/page"}'
```

Responds `201` with `{"code": "AbC123_xYz-9"}`.

When the server is started with a creation token, `POST /` additionally
requires an `Authorization: Bearer <token>` header; the scheme is
case-insensitive and the token must match exactly. Absent, malformed, or
mismatched credentials are rejected with `401` and a
`WWW-Authenticate: Bearer` header, before the request body is read.
Redirects, `HEAD`, and stats stay public.

Accepted URLs must be absolute ASCII `http`/`https` URIs of at most 2048
characters; percent-encoded non-ASCII (for example UTF-8 path segments) is
allowed. Rejected with `400`: userinfo in the authority (`user@host`),
control characters or whitespace, backslashes, characters forbidden by the
RFC 3986 component grammars, malformed percent escapes, invalid hosts or
ports (including empty ones), single-label or local names (`localhost`,
`.local`, `.internal`, …), and IP literals — IPv4 or bracketed IPv6 — that
are not globally routable (multicast, loopback, private, link-local, or
scoped addresses are refused) or that use ambiguous numeric forms such as
`127.1` or `2130706433`. No DNS lookup or fetch is performed.

Other failures: `400` malformed JSON or wrong schema, `415` unsupported
content type, `413` body larger than 8 KiB, `503` store at capacity.

### `GET /{code}` and `HEAD /{code}`

Redirect to the original destination with `308 Permanent Redirect`; the
destination is in the `Location` header. `HEAD` behaves identically but
does not increment the usage count. Unknown or malformed codes give `404`.

### `GET /{code}/stats`

Responds `200` with `{"count": <number>}`: the number of successful
redirect responses for the code. Reading stats does not increment the
count. Unknown or malformed codes give `404`.

## Errors

All errors are JSON objects of the form `{"error": "..."}` with a generic
message and no internal details. Responses for redirects, stats, and errors
carry `Cache-Control: no-store`. Methods not allowed on a route get `405`
with an `Allow` header.

## API documentation

The app factory accepts `enable_docs: bool = False`. When enabled, a
Swagger UI page is served at `/docs` (it redirects to `/docs/`), the OpenAPI
document at `/openapi.json`, and the UI assets are served locally from the
pinned `flask-swagger-ui` package — no CDN or other external URLs are
involved. When behind the Caddy proxy that strips `/api`, the page is
reachable at `/api/docs`. With `enable_docs` unset or `False`, all of those
paths return `404`. The docs page carries a restrictive
`Content-Security-Policy` (scripts restricted to same origin plus the
hashed bootstrap, `frame-ancestors 'none'`). The spec reflects the server
mode: when a creation token is configured, `POST /` is documented as
requiring bearer authentication; no token value appears in the document.

## Running locally

```
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest discover -v
```

The application factory is
`shortener.app.create_app(db_path, capacity=..., creation_token=..., enable_docs=...)`
and is intended to be served by a WSGI server such as the pinned Gunicorn.
`creation_token` defaults to `None`, which leaves `POST /` open. A
configured token must be 32–128 URL-safe ASCII characters (`[A-Za-z0-9_-]`);
an invalid value raises `ValueError` at startup. The token is never
included in error responses.

## Deployment

`compose.yaml` runs the stack with Caddy on the public edge and the
Gunicorn backend on an internal Docker network: only Caddy publishes
ports 80 and 443, and the backend is reachable exclusively through the
proxy. Caddy handles automatic HTTPS for `DOMAIN` (HTTP is redirected to
HTTPS) and forwards `/api` and everything below it to the backend with
the `/api` prefix stripped; every other path is a `404`. The backend
runs as a non-root user on a read-only filesystem with all Linux
capabilities dropped and no privilege escalation; its SQLite database
lives on a persistent volume at `/data/urls.db` owned by the app user,
so a fresh volume bootstraps successfully.

### 1. Configuration

Copy the example environment file and set your domain. `DOMAIN` is
required and must resolve to the host running Docker, with ports 80 and
443 reachable from the internet so Caddy can obtain its certificate.

```
cp .env.example .env
# edit .env: DOMAIN=short.example.com
```

### 2. Creation token

The backend requires a bearer token for `POST /` unless anonymous
creation is explicitly enabled. Generate a high-entropy token (32–128
URL-safe characters), store it in a private directory on the host, and
restrict its permissions. Compose bind-mounts it into the backend as a
readable file at `/run/secrets/creation_token`:

```
install -m 700 -d .secrets
(umask 077; python3 -c "import secrets; print(secrets.token_urlsafe(36))" > .secrets/creation_token)
chmod 444 .secrets/creation_token
```

Keep the directory at mode `0700` so only its owner can reach the file
on the host. The file itself is readable by the unprivileged container
user because Compose file-backed secrets preserve its host mode.

Keep `.secrets/` out of version control (it is git-ignored) and never
pass the token as an environment variable or command-line argument; the
production entry point (`shortener/wsgi.py`) reads it only from the
secret file and fails with a generic message if it is missing or
malformed.

### 3. Optional flags

Both flags are strict opt-ins in `.env`: only the exact value `true`
enables them.

- `ENABLE_DOCS=true` serves the Swagger UI at `/api/docs`.
- `ALLOW_ANONYMOUS_CREATION=true` removes the bearer-token requirement
  for `POST /`. In this mode the secret file is still mounted, so create
  it empty to satisfy Compose:
  `install -m 444 /dev/null .secrets/creation_token` (replaces any existing token).

### 4. Start

```
docker compose up -d --build
```

The API is then at `https://$DOMAIN/api` (for example
`POST https://short.example.com/api` with an
`Authorization: Bearer <token>` header), redirects at `https://$DOMAIN/api/{code}`,
and stats at `https://$DOMAIN/api/{code}/stats`.

## Compose smoke test

`scripts/check-compose` exercises the production `compose.yaml` end to end
in a throwaway Compose project, so it never touches a running stack, your
`.env`, or `.secrets/`. It boots the stack with Caddy publishing ephemeral
loopback ports (`tests/compose.override.yaml`), serves the `.localhost`
test domain from Caddy's internal CA, and verifies TLS with `curl --cacert`
(no certificate verification is skipped). It then asserts the edge
behaviour: HTTP redirects to HTTPS, unauthenticated `POST /api` is `401`,
authenticated creation returns `201` without a redirect, `GET` redirects
with `308` while `HEAD` does not increment the count, stats survive a
backend restart, non-`/api` paths (including `/apix`) are `404`, the docs
page is absent by default and appears with `ENABLE_DOCS=true`, and the
backend publishes no ports and runs on a read-only filesystem.

Requirements: Docker with the Compose plugin v2.24.4 or newer (for the
`!override` merge tag), `curl`, and `timeout` from coreutils.

```
scripts/check-compose
```

The run prints one `PASS` line on success and exits non-zero with
diagnostics on failure; all of its containers, networks, volumes, images,
and temporary state are removed on exit, whether the run succeeds or not.

## CI

`.github/workflows/ci.yml` runs on every pull request and push. On an
`ubuntu-24.04` GitHub-hosted runner — Docker, the Compose plugin, and curl
are preinstalled, and the quality gate falls back to its pinned Docker
image when the tools are not present locally — it runs `scripts/check`
(the quality gate) and then `scripts/check-compose` (the Compose HTTPS
smoke test above). The job has a bounded runtime and the workflow uses
minimal `contents: read` permissions with no secrets.
