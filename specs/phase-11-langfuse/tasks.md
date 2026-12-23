# Phase 11 Tasks

Tests are written first in each task. Tasks 1-3 are independent; 4 needs 3, and
5 needs 1 and 4.

1. `rag_common.tracing`: `ContentFreeExporter`, used by `configure_tracing`. → verify: unit tests (exception message and stack trace absent, `error.type` kept, normal spans otherwise unchanged); existing tracing tests pass.
2. `rag_common.app_factory`: exclude health checks and ASGI send/receive spans. → verify: unit tests (`/health` and `/ready` give no spans, another route gives exactly one).
3. `rag_providers`: add `model` to `GenerationResult`; update both providers and `StubJudge`. → verify: provider tests assert the model id; evaluation tests pass.
4. `generation.observability` and the `trace_capture_content` setting. → verify: unit tests (attributes per step; no text when capture is off; email redacted in every field when on).
5. Wire into `POST /query`. → verify: API tests for `answered`, `no_context`, `blocked_injection`, retrieval failure and generation failure (outcome, span parents, no leaked text); existing query API tests pass unchanged.
6. Configuration and docs: `docker-compose.yml`, `.env.example`, `docs/deployment/aws.md`, `docs/architecture/overview.md`, `CLAUDE.md`, README roadmap, `PROJECT_STATUS.md`. → verify: `docker compose config` is valid with the variables set and unset.
7. Gates: Ruff, mypy, pytest with coverage of at least 90%. → verify: all green.
8. Manual check with a Langfuse dev project (needs a project, its id and secret key). → verify: one real query gives one connected trace with chunk ids, scores, model, tokens and outcome; `/query` still succeeds with an unreachable endpoint. Record whether a cost is shown for Nova Micro.
