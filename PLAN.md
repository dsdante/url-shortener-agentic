# Tasks

- UI-2: Supplemental browser smoke check of the refreshed page at narrow and wide widths in light and dark mode — blocked; attempts used: 0. No browser is available in the sandbox; the markup, stylesheet, and form behavior checks run without a browser.

# Decisions

- Use Python 3.12 (a Docker image is available locally) and standard-library SQLite. Select a maintained WSGI framework and production server after checking security and availability.
- Research confirmed that Flask 3.1.3, Gunicorn 27.0.1, and flask-swagger-ui 5.36.0 install on Python 3.12. Use pinned transitive packages and serve the bundled Swagger assets locally.
- Accept public HTTP(S) destinations without fetching them; reject unsafe URL syntax. Counts represent successful redirect responses, not unique visitors or destination visits. Use durable local storage with a size limit for this single-host service.
- Caddy is the only published service. Serve documentation only when explicitly enabled, and do not depend on a third-party CDN for it at runtime.
- The reference Compose deployment is public, including link creation, with no secret or operator opt-in. Keep the backend's independently tested protected mode for custom deployments; do not expose an authentication toggle in the reference deployment. Keep storage, validation, and deployment hardening in place and document public-creation abuse risks.
- Serve a dependency-free, same-origin frontend from Caddy. Generate canonical short links at `/{code}`; match only valid code-shaped paths at the root so unrelated paths remain 404. Creation, redirects, stats, and docs are part of the API under `/api`.
- The eight-character restriction applies to creation. Keep existing 12-character links and their stats working to avoid invalidating stored URLs.
- Interpret “modern but simple” as a responsive, accessible visual refresh of the single public form, with no new controls, dependencies, or API changes.

# Questions for the user

- None.
