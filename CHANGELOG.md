# Changelog

All notable changes to CiteGuard are recorded in this file.

The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html). The versioning rules for this project are in [docs/VERSIONING.md](docs/VERSIONING.md).

## [Unreleased]

### Added

- Benchmark corpus and the first ground-truth claims (W1-15): `benchmarks/data/papers.csv` pins 19 open-access arXiv papers on image classification to an arXiv version and the SHA-256 of that version, `python -m benchmarks.papers` downloads and verifies them, and `python -m benchmarks.validate_claims` checks `claims.jsonl` against the rules in `docs/EVALUATION.md`. `python -m benchmarks.check_quotes` verifies every gold quote against its paper with the same `normalize_quote` the quote verifier uses, and `python -m benchmarks.build_claims` rewrites the claim chapters from `claims.jsonl` so their line numbers cannot drift. `references.bib` is generated from `papers.csv`. Thirty ground-truth claims are labelled and `benchmarks/LABELLING.md` describes how to add more. PDFs are not committed.
- Pin the LangFuse Python SDK and provide a standalone smoke command for sending a synthetic span from the backend image or verifying that tracing is skipped when keys are absent. Authentication and connection failures show a clear message; the backend image includes migrations and supports the ingest dependency extra.
- Development sample thesis chapter and bibliography in `samples/dev-thesis/` (decision P-06): a chapter on retrieval-augmented generation citing 12 open-access arXiv papers, with the arXiv version, licence and PDF SHA-256 of each recorded in its README. The PDFs are not committed. The area is disjoint from the benchmark corpus, which `docs/EVALUATION.md` requires to share no paper with the development set.
- Deterministic per-claim workflow helpers for cache routing and writing, evidence sanitization, quote grounding with bounded retries, and verdict progress events; shared quote normalization for the evaluator.
- Building blocks for login (W1-09): Argon2id password hashing, 15-minute JWT access tokens, and 7-day refresh tokens that are rotated on every use and stored only as a SHA-256 in the new `refresh_tokens` table (migration 0003). Reusing a rotated or logged-out refresh token revokes all of that user's refresh tokens; a user's token changes are serialized, so a concurrent refresh cannot escape that. The login routes follow.
- Login routes (W1-09): `GET /api/v1/auth/config`, `GET /api/v1/auth/me`, `POST /api/v1/auth/refresh` and `POST /api/v1/auth/logout`, and with `AUTH_MODE=dev` `POST /api/v1/auth/dev/login` and `/auth/dev/register`, which are absent in prod mode. The session lives in two HttpOnly, SameSite=Lax cookies. `uv run python -m app.auth.demo_user` creates the demo account `researcher@citeguard.local` (password `citeguard-demo`) in dev mode.
- Google login for `AUTH_MODE=prod` (W1-09): `GET /api/v1/auth/google/login` and `/auth/google/callback`, the OpenID Connect authorization code flow with PKCE. The state, nonce and verifier travel in a signed, short-lived cookie, the ID token's signature, audience, issuer, nonce and verified email are checked, and users are created on first login. The callback redirects to the new `FRONTEND_URL` setting (default `http://localhost:5173`), to `/projects` on success and to `/login?error=…` otherwise. Not yet tried with a real Google account (W4-06).
- SQLAlchemy mappings for all ten application tables, async repositories for backend persistence, and an Alembic check for drift between the models and the PostgreSQL schema.
- Frontend scaffold: Tailwind v4 with the "Editorial Scholarly Studio" design tokens (light and dark, starting from the system setting with a manual toggle that is remembered), self-hosted Inter, Newsreader and JetBrains Mono fonts, shadcn/ui-style components, routing, React Query, an API client, a login page and a project list. Signing in clears the client-side cache, so one user's data is never shown to the next. Run `pnpm dev` in `frontend/`; `/api` is proxied to `http://localhost:8000`.
- Database migrations with Alembic (async, over asyncpg). The bootstrap migration checks for PostgreSQL 18 and `uuidv7()`, enables pgvector, and creates the `adk_sessions` schema, the `lightrag` schema and the `citeguard_lightrag` role that LightRAG connects as, with the password from `LIGHTRAG_DB_PASSWORD`. Migration 0002 creates the application tables (TDD §6.1) with their constraints, HNSW cosine indexes on the embeddings and a GIN index on the chunk text, and enforces the quote-grounding rule in the database as well. Audit runs record the thesis file and section they covered. Run `uv run alembic -c backend/alembic.ini upgrade head`; without `DATABASE_URL` it targets the compose PostgreSQL on `127.0.0.1:15432`. The Python CI job now has a PostgreSQL 18 service for database tests.
- Shared Pydantic contracts for audit claims and grounded verdicts, MCP tool results, and RabbitMQ and SSE progress events.
- Audit progress now includes a terminal `RUN_FAILED` event. Cache hits emit `CACHE_HIT` followed by `VERDICT_READY`; SHA-256 values require lower-case hex, and verdict fields use the required nullable shape for strict structured output.
- FastAPI skeleton for the backend API: settings validated at startup, `GET /api/v1/health`, RFC 9457 problem-details error responses with a stable `code`, and CORS for the origins in the new `CORS_ORIGINS` variable. The API refuses to start with `AUTH_MODE=dev` and `ENVIRONMENT=production`, with an unknown `ENVIRONMENT` value, and with `AUTH_MODE=prod` unless the Google client settings and a `JWT_SECRET_KEY` of at least 32 bytes are set.
- Continuous integration on every pull request and push to `main`: Python lint, format check, strict type check with mypy and tests; frontend type check, tests and build; and a check that `CHANGELOG.md` changed, which the `skip-changelog` label overrides.
- `docker-compose.yml` with the data services: PostgreSQL 18 with pgvector, Neo4j 5.26 with APOC and RabbitMQ 4.4, each with a health check, on the `internal` network. Ports are bound to `127.0.0.1`, and PostgreSQL is published on host port 15432 (`POSTGRES_HOST_PORT`). A CI workflow starts the stack and waits for it to be healthy whenever the file changes.
- Repository scaffold: a uv workspace with the `backend` and three MCP server packages, a Vite, React and TypeScript frontend managed with pnpm, `ruff`, `pytest` and `vitest` with one smoke test each, `.env.example` and a root `.dockerignore`. Every package reads its version from `VERSION`.
- Agent instructions (`AGENTS.md`) for AI coding tools, with `CLAUDE.md` importing it so that every harness reads the same file.
- Architecture decision records (`docs/adr/`) with a process and template, and three proposed records: model selection (0001), LangFuse deployment (0002) and PDF parsing libraries (0003).
- Contributing guide (`CONTRIBUTING.md`) covering tasks and issues, branches, commit and pull-request rules, review pairs and project-specific code rules.
- Evaluation protocol (`docs/EVALUATION.md`) defining the benchmark construction, labelling rules, metric definitions, ablation profiles, injection suite and reporting rules.
- Implementation plan (`docs/IMPLEMENTATION_PLAN.md`) with per-week tasks, dependencies, milestones, cut order and risks.
- Pull request template (`.github/PULL_REQUEST_TEMPLATE.md`) with the review checklist from the contributing guide.
- Shared MCP server infrastructure (`mcp-common`) with bearer token authentication, a health endpoint, Streamable HTTP transport, automated tests, and non-root Docker images for all three MCP servers.

### Changed

- `JWT_SECRET_KEY` must be at least 32 bytes with `AUTH_MODE=dev` too, not only in prod mode. Unset in dev, the API signs with a random key and logs a warning. TDD §11.3 no longer gives it a compose default.
- TDD §11.3: RabbitMQ 4.4 instead of 4.0, published ports bound to `127.0.0.1`, PostgreSQL published on host port 15432, and start periods for the Neo4j and RabbitMQ health checks.
- Technical Design Document baseline v1.6: the Python projects form one uv workspace with a single lock file, and every image is built with the repository root as its build context. The Dockerfile templates and the `build` entries of the compose file changed accordingly.
- **New models, all served by the group's LiteLLM server, replace Gemini** (ADR 0001 accepted, TDD baseline v1.5). The fast tier is `gpt-6-luna`, the strong tier `gpt-6.1-terra`, and embeddings come from `bge-m3`, so vector columns are `vector(1024)` instead of `vector(768)`. `LITELLM_BASE_URL` and `LITELLM_API_KEY` replace `GOOGLE_API_KEY`, and `MODEL_FAST`, `MODEL_STRONG` and `MODEL_EMBEDDING` are new.
- **Docling and pdfplumber are the PDF parsing libraries; PyMuPDF is dropped** because of its AGPL licence (ADR 0003 accepted, TDD baseline v1.4). Hidden PDF text is removed at ingestion by a pdfplumber-based visibility check, and the ingest worker gets its own image variant with an `ingest` dependency extra.
- **LangFuse Cloud replaces the self-hosted LangFuse stack** (ADR 0002 accepted, TDD baseline v1.3). The compose file no longer contains LangFuse, ClickHouse, Redis or MinIO, `LANGFUSE_HOST` defaults to the EU cloud endpoint, and services start without tracing when the LangFuse keys are empty. The variables `LANGFUSE_ENCRYPTION_KEY`, `CLICKHOUSE_PASSWORD`, `REDIS_PASSWORD` and `MINIO_ROOT_PASSWORD` are no longer used.
- Technical Design Document revised to architecture baseline v1.2:
  - Paper ingestion is a dedicated `ingest-worker` service with a shared `paper_storage` volume. The earlier compose file had no consumer for the ingestion queue.
  - The per-claim workflow has a new `UNGROUNDED` route for when the judge's quote still cannot be verified after 2 retries. Such claims are reported for manual review and never cached.
  - `get_page_window` takes a `project_id`, MCP servers authenticate with `Authorization: Bearer`, and `latex-mcp` rejects paths outside the project directory.
  - Added `auth/refresh`, `auth/logout` and `auth/dev/register` to the API table.
  - Described how the `adk_sessions` and `lightrag` schemas are separated.

### Fixed

- Technical Design Document: corrected the ADK import path to `google.adk.workflow`, the LightRAG configuration (required `embedding_func`, `llm_model_func`, `initialize_storages()` and the `POSTGRES_*` / `NEO4J_USERNAME` environment variables), the backend Dockerfile (the virtualenv was built at a different path than it ran from) and the retry limit on RabbitMQ queues (quorum queues with `x-delivery-limit`).

## [0.1.0] - 2026-11-27

Design baseline. No runnable code yet.

### Added

- Technical Design Document (`docs/TDD.md`, architecture baseline v1.0) covering the agent workflow, MCP tool servers, data model, API, authentication, frontend, security, deployment and evaluation plan.
- `README.md` with a project overview based on the design.
- Semantic versioning policy (`docs/VERSIONING.md`), `VERSION` file, this changelog and the release helper `scripts/bump-version.sh`.

[Unreleased]: https://github.com/FHTW-AI25/CiteGuard/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/FHTW-AI25/CiteGuard/releases/tag/v0.1.0
