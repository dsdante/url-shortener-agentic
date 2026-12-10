# Tasks

- [todo] access — Add an optional creation token and require it by default in the production deployment unless anonymous creation is deliberately enabled. Attempts used: 0.
- [todo] spec — Add an opt-in API documentation page and OpenAPI description. Attempts used: 0.
- [todo] deploy — Wire Docker Compose and Caddy, with public deployment hardening and proxy tests. Attempts used: 0.
- [todo] ci — Run the quality and deployment checks in GitHub Actions. Attempts used: 0.
- [todo] docs — Document deployment and API use end-to-end. Attempts used: 0.

# Decisions

- Use Python 3.12 (a Docker image is available locally) and standard-library SQLite. Select a maintained WSGI framework and production server after checking security and availability.
- Research confirmed that Flask 3.1.3, Gunicorn 27.0.1, and flask-swagger-ui 5.36.0 install on Python 3.12. Use pinned transitive packages and serve the bundled Swagger assets locally.
- Accept public HTTP(S) destinations without fetching them; reject unsafe URL syntax. Counts represent successful redirect responses, not unique visitors or destination visits. Use durable local storage with a size limit for this single-host service.
- Caddy is the only published service. Serve documentation only when explicitly enabled, and do not depend on a third-party CDN for it at runtime.
- Require an operator-provided creation token by default in Docker Compose to prevent arbitrary third parties filling the store or using the domain as an anonymous redirector. Redirects and stats remain public.

# Questions for the user

- None.
