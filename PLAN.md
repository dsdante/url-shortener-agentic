# Tasks

- [todo] check-refactor — Unify duplicated local and container quality gate logic. Attempts used: 0.
- [todo] stack — Confirm maintained, license-compatible web and production server dependency pins and availability. Attempts used: 0.
- [todo] store — Implement bounded persistent SQLite storage, random codes, and atomic redirect counting. Attempts used: 0.
- [todo] api — Implement URL validation, creation, redirects, stats, and HTTP errors. Attempts used: 0.
- [todo] spec — Add an opt-in API documentation page and OpenAPI description. Attempts used: 0.
- [todo] deploy — Wire Docker Compose and Caddy, with public deployment hardening and proxy tests. Attempts used: 0.
- [todo] ci — Run the quality and deployment checks in GitHub Actions. Attempts used: 0.
- [todo] docs — Document deployment and API use end-to-end. Attempts used: 0.

# Decisions

- Use Python 3.12 (a Docker image is available locally) and standard-library SQLite. Select a maintained WSGI framework and production server after checking security and availability.
- Accept public HTTP(S) destinations without fetching them; reject unsafe URL syntax. Counts represent successful redirect responses, not unique visitors or destination visits. Use durable local storage with a size limit for this single-host service.
- Caddy is the only published service. Serve documentation only when explicitly enabled, and do not depend on a third-party CDN for it at runtime.

# Questions for the user

- None.
