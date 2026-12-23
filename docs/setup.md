# Developer Setup

## Prerequisites

- [uv](https://docs.astral.sh/uv/) ≥ 0.5 (manages Python 3.12 automatically)
- Docker + Docker Compose

## Steps

```bash
cp .env.example .env          # local config (never commit .env)
uv sync --all-packages        # creates .venv, installs all workspace members
uv run pre-commit install     # git hooks
uv run ruff check . && uv run ruff format --check .   # lint
uv run mypy .                 # typecheck
uv run pytest --cov           # tests — all gates must be green
docker compose up -d --build  # postgres + all services
```

Verify: `curl localhost:8001/health` … `:8004/health` all return
`{"status":"ok","service":"<name>"}`.

## Everyday commands

| Command | Purpose |
|---|---|
| `uv run ruff check --fix . && uv run ruff format .` | auto-fix lint + format |
| `uv run ruff check . && uv run ruff format --check .` | lint gate |
| `uv run mypy .` | typecheck gate |
| `uv run pytest --cov` | test gate (run all gates before every commit) |
| `docker compose up -d --build` / `docker compose down` | local stack |
| `uv add <pkg> --package rag-<svc>` | add a dependency to one service |

## Repository conventions

- Specs first: no implementation without `specs/phase-N-*/spec.md`.
- Decisions go in `docs/adr/` (sequential numbering).
- Tests live next to the code they test (`libs/*/tests`, `services/*/tests`);
  test files need unique basenames across the repo (pytest rootdir constraint).

## AWS deployment

Phase 10 deployment artifacts live under [`infra/aws`](../infra/aws) with the
operator runbook in [`docs/deployment/aws.md`](deployment/aws.md). Use that
path for Terraform validation, ECR image publishing, ECS rollout, migration,
and smoke-test steps.
