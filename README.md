# URL shortener

Maps long URLs to 8-character short codes, redirects to them, and reports
usage counts. Links created before the eight-character format still resolve.
The reference deployment (`compose.yaml`) is public: any
visitor can create links without signing in or supplying credentials. It runs Caddy on
the public edge with automatic HTTPS and a Gunicorn backend on an internal
Docker network; only Caddy publishes ports.

## Deployment

**Prerequisites:** a DNS `A`/`AAAA` record for your `DOMAIN` pointing at the
host running Docker, with TCP ports **80 and 443** reachable for HTTP-to-HTTPS
redirection and automatic certificates. Check out this repository on the
host and install Docker with Compose v2. The examples use `curl` to call the
API.

### 1. Configuration

```
cp .env.example .env
# edit .env: DOMAIN=short.example.com
```

`DOMAIN` is the only required setting. No secrets or token files are needed.

### 2. Public creation

Creation is open to any visitor: `POST /api` and the web form work without
credentials. **Abuse trade-off:** anyone who can reach the site can create
links — they can exhaust the 10,000-code capacity and park redirects to
arbitrary syntactically valid third-party destinations under your domain.
There is no endpoint to delete or expire links; the store is capped at
10,000 codes and answers `503` when full.

When upgrading an existing Compose deployment, remove
`ALLOW_ANONYMOUS_CREATION` from `.env` and retire the unused
`.secrets/creation_token` file. Existing links and counts are retained.

### 3. Optional flags

`ENABLE_DOCS=true` in `.env` (only the exact value `true` enables it) serves
[Swagger UI and OpenAPI](#api-documentation-opt-in) at `/api/docs`.

### 4. Start and verify

```
docker compose up -d --build
docker compose ps          # backend should report "healthy" (may take ~15 s)
docker compose logs backend
docker compose logs caddy  # shows ACME certificate issuance for DOMAIN
```

Open `https://short.example.com/` (substituting your domain) to verify the
frontend over HTTPS. Only Caddy publishes ports; the backend is reachable
through `/api`.

### 5. Stopping, state, and backup

`docker compose down` keeps the named volumes: `backend-data` (the SQLite
database), `caddy-data`, and `caddy-config`. Do **not** use `down -v` unless
you intend to destroy stored links and certificate state.

For a consistent database backup, stop the backend so no writes are in
flight, copy the file out, and start it again. Protect the backup — it
contains destination URLs and may be sensitive. For an online backup use
SQLite's own mechanisms (`.backup` in the `sqlite3` shell or `VACUUM INTO`):

```
docker compose stop backend
docker compose cp backend:/data/urls.db ./urls-backup.db
docker compose start backend
```

## API

The service is served at `https://$DOMAIN`. The exact root `/` serves a
browser creation form: one destination URL field, no credentials, and the
short link is shown in the page (JavaScript required). The canonical public
redirect URL is `https://$DOMAIN/{code}`. Newly created codes have exactly
8 ASCII alphanumeric characters (A-Z, a-z, 0-9); earlier codes have 12 URL-safe
characters. Caddy forwards both to the backend unchanged. It
also forwards `/api` and everything below it to the backend with the prefix
stripped.

| Public path              | Purpose                             |
| ------------------------ | ----------------------------------- |
| `GET`/`HEAD /{code}`      | canonical public redirect (`308`)   |
| `POST /api`              | create a short link                 |
| `GET`/`HEAD /api/{code}`  | API redirect (`308`)                |
| `GET /api/{code}/stats`  | usage count                         |
| `GET /api/docs` (opt-in) | Swagger UI                          |

### `POST /api` — create a link

Requires `Content-Type: application/json` and a body of exactly one member,
`url`, holding a string. The reference deployment needs no credentials.

Accepted URLs are absolute ASCII `http`/`https` URIs of at most 2048
characters; percent-encoded non-ASCII is allowed. Rejected with `400`:
userinfo in the authority, control characters or whitespace, backslashes,
RFC 3986 forbidden characters, malformed percent escapes, invalid hosts or
ports, single-label or local names (`localhost`, `.local`, `.internal`, …),
and IP literals that are not globally routable or use ambiguous numeric forms
such as `127.1`. **No DNS lookup or fetch is performed:** validation is
purely syntactic, so an accepted link may still point at malicious content.

Status codes: `201` with `{"code": "AbCd1234"}` (newly created codes are
exactly 8 characters from A-Z, a-z, 0-9, case-sensitive); `400` malformed
JSON, wrong schema, or invalid URL; `413` body larger than 8 KiB; `415`
unsupported content type; `503`
store at capacity (10,000 codes by default, with no endpoint to delete or
expire links).

### Redirects and usage stats

Both the generated short-link path `/{code}` and the API endpoint `/api/{code}`
return `308 Permanent Redirect` with the destination in `Location`.
`HEAD` behaves identically but does **not** increment the usage count.
`GET /api/{code}/stats`: `200` with `{"count": <number>}`, the number of successful `GET`
redirect responses; `HEAD` redirects and reading stats do not increment
the count. Unknown or malformed codes give `404` on both routes.

### Errors

Backend errors are JSON objects `{"error": "..."}` with generic messages and
no internal details. Redirect, stats, and error responses carry
`Cache-Control: no-store`; disallowed methods get `405` with an `Allow`
header. Caddy-generated errors (for example when the backend is down) are
not necessarily JSON.

### Examples

Create a link, inspect the redirect, and read the usage count:

```
curl -sS -H 'Content-Type: application/json' \
       -d '{"url": "https://example.com/some/page"}' \
       https://short.example.com/api
# => {"code": "AbCd1234"}
curl -sS -i https://short.example.com/AbCd1234
# => HTTP/2 308 ... Location: https://example.com/some/page
curl -sS https://short.example.com/api/AbCd1234/stats
# => {"count": 1}
```

### API documentation (opt-in)

With `ENABLE_DOCS=true`, use `/api/docs` for Swagger UI and
`/api/openapi.json` for the OpenAPI document. Both return `404` by default.
