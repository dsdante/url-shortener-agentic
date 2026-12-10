# URL shortener

Build a simple URL shortening web service.

It should be deployed with docker compose. Use Caddy as a reverse proxy, define its domain name in `.env`.

The frontend should be available at `https://domain-name` (set in `.env`), the backend should be available at
`https://domain-name/api` (the `/api` part should be stripped by the proxy before passing to the backend). Add an option
to expose its Swagger or Scalar page at `/api/docs`.

The backend should at least implement the following methods:
`POST /` (with `{"url": "..."}` in the body) - validates the URL and returns `{"code": "..."}`.
`GET /{code}` - HTTP 308 Permanent Redirect to the original URL.
`GET /{code}/stats` - usage count.
Implement the appropriate HTTP return codes for all errors and validation failures.

Make all components secure for deployment in the internet.

Add GitHub CI checks.

Document deployment of the service and the backend API in `README.md`. Only put there the information that is relevant
to the administrator and integration developers.

## Visitor access

The service must be available to any visitor without signing in.

- Generated URLs must not contain the `/api` segment.
- Treat `/api/{code}` as part of the API; do not describe it as a legacy path.
- Generate URL codes exactly 8 characters long, using only ASCII letters (A-Z, a-z) and digits (0-9).

## Frontend appearance

Modernize the UI while keeping it simple.
