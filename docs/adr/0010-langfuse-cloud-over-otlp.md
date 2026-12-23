# ADR-0010: Langfuse Cloud for RAG observability, fed by the existing OTel setup

- **Status:** Accepted
- **Date:** 2026-12-24
- **Extends:** ADR-0008

## Context

ADR-0008 gave every service HTTP request spans. They show which service is
slow or failing, but not why an answer was bad: the question, retrieved
chunks, prompt, model output and token usage are not recorded. Langfuse Cloud
was chosen to show these.

Langfuse Cloud accepts OTLP over HTTP, which `rag_common.tracing` already
exports. It can also be fed by its own Python SDK, which by default attaches
itself to the same global `TracerProvider` that `configure_tracing` installs.

Langfuse Cloud is a third party. Questions, chunks and raw model output can
contain personal data; today only the final answer is redacted.

## Decision

1. **Send spans to Langfuse directly over OTLP/HTTP; do not add the Langfuse
   SDK.** `configure_tracing` stays the only place that sets up tracing.
   Turning Langfuse on is configuration: the endpoint plus auth headers.
2. **Add RAG detail as span attributes** using the OpenTelemetry API and the
   `langfuse.*` attribute names, which Langfuse gives precedence over the
   generic `gen_ai.*` ones.
3. **Content capture is opt-in and always redacted.** Without
   `RAG_TRACE_CAPTURE_CONTENT=true`, only metadata is sent (chunk ids, scores,
   model, token counts, timings). With it, every captured text goes through
   `redact_pii` before it is set on a span. Capture stays off in production.
4. **Use the EU region** (`cloud.langfuse.com`), matching the `eu-west-1`
   deployment.
5. **Strip exception messages and stack traces from every exported span**, in
   `rag_common.tracing`. OpenTelemetry's instrumentation records them on its
   own, and they can contain prompts or SQL parameters.
6. **Export only from `generation` and `retrieval`**, the two services on the
   query path.

## Alternatives considered

- **Langfuse Python SDK.** Offers helpers, prompt management and scoring, and
  an export-time masking hook. Rejected for now: it adds a dependency and a
  second party configuring the global provider, and its default filter drops
  plain HTTP spans, which can leave child spans disconnected.
- **OpenTelemetry Collector in front of Langfuse.** Would allow several
  destinations and central redaction. Rejected for now: one more service to
  run for a single destination.
- **Self-hosted Langfuse.** Keeps data in our AWS account, but adds
  infrastructure to operate.

## Consequences

- No new runtime dependency. Local dev and CI stay offline, because tracing is
  still a no-op without an endpoint.
- Langfuse's masking hook only covers spans exported through its SDK, so
  **redaction is entirely our responsibility**. `redact_pii` is regex-based
  (email, phone, card, SSN) and will not catch names or addresses. Enabling
  content capture means accepting that risk.
- `configure_tracing` supports one destination. Sending service telemetry to a
  second backend as well means adding a Collector, without changing the spans.
- `langfuse.*` attribute names tie the instrumentation to Langfuse. They are
  confined to one module in `generation`, so switching vendor touches one file.
- Traces show an exception's type but not its message; the message is only in
  the service logs. This applies to any OTLP destination, not just Langfuse.
- Langfuse prompt management and scores are not available through this path;
  adopting them means revisiting the SDK decision.

## References

- <https://langfuse.com/integrations/native/opentelemetry>
- <https://langfuse.com/docs/observability/features/masking>
- <https://langfuse.com/faq/all/existing-otel-setup>
