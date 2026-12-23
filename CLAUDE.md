# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
uv sync --all-packages   # plain `uv sync` installs only the empty workspace root

# Gates, run all before every commit
uv run ruff check . && uv run ruff format --check .
uv run mypy .
uv run pytest --cov

uv run ruff check --fix . && uv run ruff format .   # autofix
docker compose up -d --build   # postgres, ElasticMQ and all 4 services (ports 8001-8004)

uv run pytest path/to/test_file.py::test_name   # single test
uv run pytest libs/common services/retrieval    # subset of packages
uv add <pkg> --package rag-<svc>                # add a dependency to one member
```

Nothing applies migrations automatically, including `docker compose up`. Alembic reads the process environment, not `.env`:

```bash
RAG_DATABASE_URL=postgresql+asyncpg://rag:rag_dev_password@localhost:5432/rag \
  uv run alembic -c services/ingestion/alembic.ini upgrade head
```

### Gated tests

- `*_integration.py` tests are skipped unless `RAG_TEST_DB_URL` points at a Postgres with pgvector. They run `alembic downgrade base` first, which **wipes that database**, so never point it at the dev DB. The modules share the database, so don't run them concurrently.
- `test_llm_smoke_*` tests call real Bedrock and run whenever `AWS_REGION` or `AWS_DEFAULT_REGION` is set. The `llm-smoke` workflow runs them through the `AWS_DEPLOY_ROLE_ARN` OIDC role and skips when that secret is missing.

## Architecture

A uv workspace with four FastAPI services (`services/*`) and shared libraries (`libs/*`, imported as `rag_<name>`). Services never import each other, only `libs/*`; data crossing a service boundary uses `rag_contracts` models (ADR-0002).

**Ingest path:** `ingestion` extracts text, commits a `pending` document, then sends an SQS message. `processing` runs an SQS consumer inside its app lifespan (normalize → metadata → chunk → embed → store).

**Query path:** `generation` checks for prompt injection, calls `retrieval` over HTTP, builds a prompt with numbered context blocks, maps `[n]` markers in the answer back to chunks as citations, and redacts PII from the answer. `retrieval` runs pgvector KNN and Postgres full-text search, then fuses them with Reciprocal Rank Fusion.

### Things that span multiple files

- **Database:** all services share one Postgres (ADR-0004). Models live in `libs/db`, but the only migration lineage is in `services/ingestion/alembic/`, whichever service uses the table.
- **SQS semantics (ADR-0009, supersedes the ADR-0005 jobs table):** delivery is at-least-once, so processing must stay idempotent (it replaces a document's chunks). A message is deleted only on success; redrive handles retries and the DLQ. `RAG_MAX_RECEIVE_COUNT` must equal `maxReceiveCount` in both `infra/local/elasticmq.conf` and Terraform. If the send fails, ingestion deletes the new document, returning 503 for AWS client errors. Re-uploading content that is still `pending` re-sends its message instead of returning 409.
- **Providers (ADR-0006):** embeddings and generation go through protocols in `libs/providers`, selected by `RAG_EMBEDDING_PROVIDER` / `RAG_GENERATION_PROVIDER` (`fake` or `bedrock`). The default is `fake`, including in docker compose, and fake embeddings carry no semantic meaning. `processing` and `retrieval` must use the same embedding provider.
- **Embedding dimension:** 1024 is set in `rag_db.models`, `rag_providers.embedding` and the migrations. Changing it needs a migration and re-embedding.
- **App wiring:** every service is built by `rag_common.app_factory.create_app` (health endpoints, request logging, tracing). Raise `RagPlatformError` subclasses for domain errors; the factory renders them as the JSON error envelope. Settings subclass `BaseServiceSettings` and use the `RAG_` env prefix.
- **Tracing (ADR-0008, ADR-0010):** exporting is a no-op unless `RAG_OTEL_EXPORTER_ENDPOINT` is set; in production it targets Langfuse Cloud, a third party. `ContentFreeExporter` strips exception messages from all exported spans. All `langfuse.*` attributes live in `generation/observability.py`; put text on a span only through its redacting, capture-gated helpers. Don't set the endpoint in `.env`, because tests read that file; use the `LANGFUSE_*` variables, which only docker compose reads.
- **Dockerfiles** copy each `libs/*/src` explicitly, so a service that gains a workspace lib dependency needs a new `COPY` line. A new package also needs adding to `mypy_path` and coverage `source` in the root `pyproject.toml`.

## Conventions

- Spec-driven: no implementation without `specs/phase-N-*/spec.md` (alongside `design.md` and `tasks.md`). Decisions go in sequentially numbered `docs/adr/` files.
- Test files and test helper modules need unique basenames across the whole repo (`test_<service>_health.py`); duplicates cause pytest "import file mismatch" errors.
- Unit tests run the ORM models on in-memory SQLite, so keep model types portable (see `PortableJSON`). Vector and full-text queries only work on Postgres and belong in integration tests.
- mypy is `--strict`, and Ruff enforces Google-style docstrings outside tests.
- The coverage gate is 90%; add tests rather than lowering it.
