# Tasks

- `public-compose` — Make the reference Compose deployment accept anonymous creation without provisioning a secret; update deployment and HTTPS smoke coverage. Status: in progress. Attempts used: 0.
- `public-form` — Remove the creation-token UI and request handling from the public form; update browser tests and deployment documentation. Status: todo. Attempts used: 0.
- `public-spec` — Ensure the public OpenAPI document advertises no bearer credentials while keeping protected application-factory behavior intact. Status: todo. Attempts used: 0.

# Decisions

- Use Python 3.12 (a Docker image is available locally) and standard-library SQLite. Select a maintained WSGI framework and production server after checking security and availability.
- Research confirmed that Flask 3.1.3, Gunicorn 27.0.1, and flask-swagger-ui 5.36.0 install on Python 3.12. Use pinned transitive packages and serve the bundled Swagger assets locally.
- Accept public HTTP(S) destinations without fetching them; reject unsafe URL syntax. Counts represent successful redirect responses, not unique visitors or destination visits. Use durable local storage with a size limit for this single-host service.
- Caddy is the only published service. Serve documentation only when explicitly enabled, and do not depend on a third-party CDN for it at runtime.
- The reference Compose deployment is public, including link creation, with no secret or operator opt-in. Keep the backend's independently tested protected mode for custom deployments; do not expose an authentication toggle in the reference deployment. Keep storage, validation, and deployment hardening in place and document public-creation abuse risks.
- Serve a dependency-free, same-origin frontend from Caddy. It creates and displays short links using the existing API. Keep short links at `/api/{code}` and unrelated paths at 404.

# Questions for the user

- None.
