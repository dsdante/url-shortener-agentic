# Tasks

- T1: Cover browser form submission, safe link rendering, and error handling in CI — in progress; attempts used: 0.
- D1: Rewrite README for administrators and API integrators only — todo; attempts used: 0.

# Decisions

- Use Python 3.12 (a Docker image is available locally) and standard-library SQLite. Select a maintained WSGI framework and production server after checking security and availability.
- Research confirmed that Flask 3.1.3, Gunicorn 27.0.1, and flask-swagger-ui 5.36.0 install on Python 3.12. Use pinned transitive packages and serve the bundled Swagger assets locally.
- Accept public HTTP(S) destinations without fetching them; reject unsafe URL syntax. Counts represent successful redirect responses, not unique visitors or destination visits. Use durable local storage with a size limit for this single-host service.
- Caddy is the only published service. Serve documentation only when explicitly enabled, and do not depend on a third-party CDN for it at runtime.
- Require an operator-provided creation token by default in Docker Compose to prevent arbitrary third parties filling the store or using the domain as an anonymous redirector. Redirects and stats remain public.
- Serve a dependency-free, same-origin frontend from Caddy. It creates and displays short links using the existing API; browser users enter the optional creation token per submission, with no application persistence. Keep short links at `/api/{code}` and unrelated paths at 404.

# Questions for the user

- None.
