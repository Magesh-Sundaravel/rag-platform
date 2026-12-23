# Phase 11 Specification: RAG Observability with Langfuse Cloud

- **Status:** Accepted
- **Date:** 2026-12-24
- **Phase:** 11
- **Decision record:** ADR-0010

## Problem

When `/query` returns a poor answer, nothing records why. Existing traces
(ADR-0008) contain only HTTP requests and timings, so we cannot tell whether
retrieval returned the wrong chunks, the model ignored good ones, or how many
tokens the answer used.

## Goal

For any `/query` request, one Langfuse trace shows what was asked, what was
retrieved, what the model did with it, and how long and how many tokens each
step took.

## Scope

### Trace content (`generation`)

| Observation | Type | Always recorded | Only with content capture |
|---|---|---|---|
| `POST /query` (existing server span, trace root) | `span` | `top_k`, number of filters, outcome | question, final answer |
| `retrieve` | `retriever` | chunk ids, document ids, scores | query, chunk texts |
| `generate` | `generation` | model id, input and output tokens | prompt, raw model output |

1. `outcome` is one of `answered`, `no_context`, `blocked_injection` or
   `error`. A blocked question has no child spans, and with no context there
   is no `generate` span.
2. The existing `generation -> retrieval` HTTP spans sit under `retrieve`, so
   retrieval latency is visible without changing the `retrieval` code.
3. Failed steps are marked as errors with the exception type only. Exception
   messages and stack traces are never exported, from any service, since they
   may contain content. Today the OpenTelemetry FastAPI library adds both to
   the server span on any unhandled error, so this needs an export-time filter.
4. `GenerationResult` gains the model id, so the span reports the model that
   was actually used, including `fake`.

### Privacy

1. New setting `trace_capture_content: bool = False`
   (`RAG_TRACE_CAPTURE_CONTENT`) on the generation service.
2. When on, every text in the last column above passes through `redact_pii`
   before being set on a span. There is no option to send unredacted text.

### Noise reduction (`rag_common.app_factory`)

Checked on the current code: each request produces one server span plus three
internal `http send` spans, and `/health` is traced too. Load balancer checks
would fill Langfuse with empty traces.

1. Exclude `/health` and `/ready` from tracing.
2. Exclude the internal ASGI `send` and `receive` spans.

### Configuration

Set on `generation` and `retrieval` only:

| Variable | Value |
|---|---|
| `RAG_OTEL_EXPORTER_ENDPOINT` | `https://cloud.langfuse.com/api/public/otel/v1/traces` |
| `OTEL_EXPORTER_OTLP_HEADERS` | `Authorization=Bearer%20<secret-key>,langfuse-project-id=<project-id>,x-langfuse-ingestion-version=4` |

- The endpoint must include `/v1/traces`; the exporter uses it unchanged.
- `OTEL_EXPORTER_OTLP_HEADERS` is read by the exporter from the process
  environment, **not** from `.env`. It contains the secret key. For Docker
  Compose, set the `LANGFUSE_*` variables from `.env.example` instead.
- Without the ingestion-version header, Langfuse may show data up to 10
  minutes late.
- On AWS, set the endpoint through `service_environment` and the headers
  through `service_secrets`. Leave the global `otel_exporter_endpoint`
  variable unset, because it applies to all four services. No Terraform code
  changes are needed.
- Use separate Langfuse projects for dev and prod.

Document both variables and the setup steps in `.env.example`,
`docs/deployment/aws.md` and `docs/architecture/overview.md`.

## Out of scope

- Tracing `ingestion` and `processing`, or linking them through SQS.
- User and session grouping: `QueryRequest` has no user or session id.
- Sending `rag_evaluation` scores to Langfuse, prompt management, user
  feedback.
- Separate spans for vector search, full-text search and query embedding.
- Sampling: every query is traced.
- Improving `redact_pii`, and redacting citation snippets in the API response.

## Testing

All automated tests are offline and use an in-memory span exporter.

- A successful query produces the expected span names, parents, types and
  attributes.
- `no_context`, `blocked_injection`, retrieval failure and generation failure
  each record the right outcome and spans.
- With capture off (the default), no span contains the question, chunk text,
  prompt or answer.
- With capture on, an email address placed in the question, a chunk and the
  model output is absent from every span.
- An unhandled exception's message is absent from every exported span, and its
  type is present.
- `/health` and `/ready` produce no spans.
- API responses are identical with tracing on and off.

Manual check, once, against a Langfuse dev project: run one real query and
confirm the trace layout and token counts, and whether Langfuse shows a cost
for `amazon.nova-micro-v1:0`. If it does not, add a custom model price there.

## Acceptance Criteria

- [ ] One `/query` request appears in Langfuse as one connected trace covering
      `generation` and `retrieval`.
- [ ] The trace shows chunk ids with scores, model id, token counts and outcome.
- [ ] By default no question, chunk, prompt or answer text leaves the service.
- [ ] With capture on, all captured text is redacted first.
- [ ] No exception message or stack trace is exported.
- [ ] Health checks create no traces.
- [ ] If Langfuse is unreachable, `/query` still succeeds.
- [ ] With no endpoint set, nothing is exported.
- [ ] Gates green.

## Decisions

- **Region:** EU (`cloud.langfuse.com`).
- **Content capture:** off in production. It may be turned on in dev.

## Open question

- **How long should traces be kept?** Depends on the Langfuse plan and on any
  data-retention obligations; not checked here. Does not block implementation.
