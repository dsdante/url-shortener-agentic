# URL shortener

Maps long URLs to 12-character short codes, redirects to them, and reports
usage counts. The reference deployment (`compose.yaml`) runs Caddy on the
public edge with automatic HTTPS and a Gunicorn backend on an internal Docker
network; only Caddy publishes ports.

## Deployment

**Prerequisites:** a DNS `A`/`AAAA` record for your `DOMAIN` pointing at the
host running Docker, with TCP ports **80 and 443** reachable for HTTP-to-HTTPS
redirection and automatic certificates. Check out this repository on the
host and install Docker with Compose v2. The examples use Python 3 to generate
a token and `curl` to call the API.

### 1. Configuration

```
cp .env.example .env
# edit .env: DOMAIN=short.example.com
```

### 2. Creation token

Creation requires a bearer token unless anonymous creation is explicitly
enabled. Generate a high-entropy token (32–128 URL-safe characters
`[A-Za-z0-9_-]`) in a private directory with tight permissions; Compose
mounts it into the backend as a readable file at `/run/secrets/creation_token`:

```
install -m 700 -d .secrets
(umask 077; python3 -c "import secrets; print(secrets.token_urlsafe(36))" > .secrets/creation_token)
chmod 444 .secrets/creation_token
```

Keep the directory at mode `0700`, keep `.secrets/` out of version control
(it is git-ignored), and never pass the token as an environment variable or
command-line argument. The backend refuses to start if the token file is
missing, malformed, or outside the 32–128 character format.

### 3. Optional flags

Both flags are strict opt-ins in `.env`: only the exact value `true` enables
them.

- `ENABLE_DOCS=true` enables [Swagger UI and OpenAPI](#api-documentation-opt-in).
- `ALLOW_ANONYMOUS_CREATION=true` removes the bearer-token requirement for
  `POST /api`. **Abuse trade-off:** anyone who can reach the site can create
  links — they can exhaust the 10,000-code capacity and park redirects to
  arbitrary syntactically valid destinations under your domain. Enable it
  only if you accept that; in this mode the secret file is still mounted, so
  use an empty `.secrets/creation_token` if starting without a token.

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

### 5. Stopping, state, backup, and rotation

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

To rotate the token, replace the file in the private directory and recreate
the backend; existing links and counts are unaffected, and clients with the
old token stop being able to create links:

```
tmp=$(mktemp .secrets/creation_token.XXXXXX) &&
  python3 -c "import secrets; print(secrets.token_urlsafe(36))" > "$tmp" &&
  chmod 444 "$tmp" &&
  mv -f "$tmp" .secrets/creation_token &&
  docker compose up -d --force-recreate backend
```

## API

The service is served at `https://$DOMAIN`. The exact root `/` serves a
browser creation form (destination URL plus an optional creation-token field;
JavaScript required; the page does not save the token). Caddy forwards
`/api` and everything below it to the backend with the prefix stripped.

| Public path              | Purpose                             |
| ------------------------ | ----------------------------------- |
| `POST /api`              | create a short link                 |
| `GET /api/{code}`        | redirect to the destination (`308`) |
| `HEAD /api/{code}`       | redirect, does not increment count  |
| `GET /api/{code}/stats`  | usage count                         |
| `GET /api/docs` (opt-in) | Swagger UI                          |

### `POST /api` — create a link

Requires `Content-Type: application/json` and a body of exactly one member,
`url`, holding a string. A configured creation token is required unless
anonymous creation is enabled.

Accepted URLs are absolute ASCII `http`/`https` URIs of at most 2048
characters; percent-encoded non-ASCII is allowed. Rejected with `400`:
userinfo in the authority, control characters or whitespace, backslashes,
RFC 3986 forbidden characters, malformed percent escapes, invalid hosts or
ports, single-label or local names (`localhost`, `.local`, `.internal`, …),
and IP literals that are not globally routable or use ambiguous numeric forms
such as `127.1`. **No DNS lookup or fetch is performed:** validation is
purely syntactic, so an accepted link may still point at malicious content.

Status codes: `201` with `{"code": "AbC123_xYz-9"}` (codes are 12 URL-safe,
case-sensitive characters); `400` malformed JSON, wrong schema, or invalid
URL; `401` missing, malformed, or mismatched `Authorization: Bearer` header
(checked before the body is read; response carries `WWW-Authenticate: Bearer`);
`413` body larger than 8 KiB; `415` unsupported content type; `503` store at
capacity (10,000 codes by default, with no endpoint to delete or expire
links).

### `GET`/`HEAD /api/{code}` and `GET /api/{code}/stats`

Redirect: `308 Permanent Redirect` with the destination in `Location`.
`HEAD` behaves identically but does **not** increment the usage count.
Stats: `200` with `{"count": <number>}`, the number of successful `GET`
redirect responses; `HEAD` redirects and reading stats do not increment
the count. Unknown or malformed codes give `404` on both routes.

### Errors

Backend errors are JSON objects `{"error": "..."}` with generic messages and
no internal details. Redirect, stats, and error responses carry
`Cache-Control: no-store`; disallowed methods get `405` with an `Allow`
header. Caddy-generated errors (for example when the backend is down) are
not necessarily JSON.

### Examples

Create a link, inspect the redirect, and read the usage count. To keep the
token out of process arguments, shell history, and temporary files, pass the
authorization header via a curl config on standard input:

```
printf 'header = "Authorization: Bearer %s"\n' "$(cat .secrets/creation_token)" |
  curl -q -sS -K - -H 'Content-Type: application/json' \
       -d '{"url": "https://example.com/some/page"}' \
       https://short.example.com/api
# => {"code": "AbC123_xYz-9"}
curl -sS -i https://short.example.com/api/AbC123_xYz-9
# => HTTP/2 308 ... Location: https://example.com/some/page
curl -sS https://short.example.com/api/AbC123_xYz-9/stats
# => {"count": 1}
```

### API documentation (opt-in)

With `ENABLE_DOCS=true`, use `/api/docs` for Swagger UI and
`/api/openapi.json` for the OpenAPI document. Both return `404` by default.
