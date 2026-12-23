# Phase 11 Design

## Trace shape

```text
POST /query                 FastAPI server span (root)   [generation]
├── retrieve                type=retriever               [generation]
│   └── POST                httpx client span            [generation]
│       └── POST /search    FastAPI server span          [retrieval]
└── generate                type=generation              [generation]
```

The existing server span is used as the root instead of adding another span:
it is the current span inside the route handler, and Langfuse takes a trace's
input and output from its root observation.

## `rag_common.tracing`: no exception content leaves the process

On an unhandled error, `FastAPIInstrumentor` records an `exception` event
(message and stack trace) and copies the message into the span status. The
span API also does this for any exception leaving a `with` block.

A small wrapper around the OTLP exporter handles all of these in one place:

```python
class ContentFreeExporter(SpanExporter):
    """Drops span events and status descriptions before exporting."""

    def export(self, spans):
        return self._inner.export([_strip(span) for span in spans])
```

- `_strip` builds a new `ReadableSpan` from the original without events and
  without the status description. It copies `exception.type` from the event to
  the `error.type` attribute, so the failure is still identifiable.
- `shutdown` and `force_flush` delegate to the inner exporter.
- `configure_tracing` passes
  `ContentFreeExporter(OTLPSpanExporter(endpoint=...))` to the
  `BatchSpanProcessor`. Export runs in the background, so a slow or
  unreachable Langfuse does not affect requests.

It drops all events, not just exceptions, because nothing here uses others.

## `rag_common.app_factory`: less noise

```python
FastAPIInstrumentor.instrument_app(
    app, excluded_urls="/health$,/ready$", exclude_spans=["receive", "send"]
)
```

`excluded_urls` are regexes searched in the URL, so they are anchored with `$`
to avoid matching paths that merely contain those words.

## `rag_providers`: model id

`GenerationResult` gains a required `model: str`. `BedrockGenerationProvider`
returns `self.model`, `FakeGenerationProvider` returns `"fake"`, and the
`StubJudge` in the evaluation tests is updated.

## `generation.observability`: all Langfuse attribute names

A new module holds every `langfuse.*` name, so `routes.py` stays free of them.

| Function | Span | Sets |
|---|---|---|
| `record_request(request, capture)` | current (root) | `top_k`, filter count, `outcome=error`; question if capturing |
| `record_outcome(outcome, answer, capture)` | current (root) | final `outcome`; answer if capturing |
| `retrieve_span(query, capture)` | opens `retrieve` | type; query if capturing |
| `record_chunks(span, items, capture)` | `retrieve` | ids and scores; chunk texts if capturing |
| `generate_span(prompt, capture)` | opens `generate` | type; prompt if capturing |
| `record_generation(span, result, capture)` | `generate` | model, token usage; raw output if capturing |

Attributes used:

| Data | Attribute |
|---|---|
| Step type | `langfuse.observation.type` |
| Input / output | `langfuse.observation.input` / `langfuse.observation.output` (JSON strings) |
| Model | `langfuse.observation.model.name` |
| Tokens | `langfuse.observation.usage_details` = `{"input": n, "output": n}` (JSON string) |
| `top_k`, `filter_count`, `outcome` | `langfuse.observation.metadata.<key>` |

- **Redaction:** one private helper, `_set_text`, is the only code that puts
  text on a span. It does nothing unless capturing, and always calls
  `redact_pii`. Chunk texts go through the same function before being encoded.
- **Filter values are never recorded**, only how many there were, because they
  can contain filenames.
- **Outcome starts as `error`** and is overwritten on success. Any failure path
  is therefore labelled correctly without `try`/`except` in the route.
- **Tracing off:** the functions operate on OpenTelemetry's no-op span. They
  return early when `span.is_recording()` is false, so nothing is redacted or
  encoded needlessly.

## `generation.routes`

```python
record_request(request, capture)
if detect_prompt_injection(request.question):
    record_outcome("blocked_injection", None, capture)
    raise InvalidInputError(...)

with retrieve_span(request.question, capture) as span:
    search_response = await retrieval_client.search(...)
    record_chunks(span, search_response.items, capture)
if not search_response.items:
    record_outcome("no_context", _NO_CONTEXT_ANSWER, capture)
    return QueryResponse(...)

prompt = build_prompt(...)
with generate_span(prompt, capture) as span:
    result = await generator.generate(prompt)
    record_generation(span, result, capture)
...
record_outcome("answered", answer, capture)
```

`capture` comes from a FastAPI dependency that reads
`Settings().trace_capture_content`, like the existing client and provider
dependencies, so tests can override it. Requests that fail Pydantic validation
never reach the handler and have no outcome.

## Configuration

- `generation.config.Settings`: `trace_capture_content: bool = False`.
- `docker-compose.yml` maps `LANGFUSE_OTLP_ENDPOINT`, `LANGFUSE_OTLP_HEADERS`
  and `LANGFUSE_CAPTURE_CONTENT` from `.env` to the variables the services
  read, defaulting to off. The names differ on purpose: services and tests
  also read `.env` directly, so a `RAG_OTEL_EXPORTER_ENDPOINT` there would make
  local test runs export traces.
- **Production:** endpoint through `service_environment`, headers through
  `service_secrets`. `RAG_TRACE_CAPTURE_CONTENT` is left unset, which means
  off. The deployment guide states that it must stay unset.

## Tests

- OpenTelemetry allows the global tracer provider to be set once per process.
  A session-scoped fixture installs one with an in-memory exporter wrapped in
  `ContentFreeExporter`, and each test clears it.
- `httpx.MockTransport` bypasses the httpx instrumentation, so automated tests
  cannot see the `generation -> retrieval` client span. That link is covered by
  the manual check.

## Checked while designing

Run against the installed library versions:

- The server span is the current span in a handler behind `create_app`.
- An unhandled model error currently leaks its message onto the `/query` span.
- A prototype of `_strip` removes it, keeps `error.type`, and the result still
  encodes to OTLP.
- The exclusion settings drop `/health` and `/ready` but keep
  `/documents/ready-report`.

Not checked, because it needs a Langfuse account: how the trace looks in
Langfuse, whether the `usage_details` keys are recognised, and whether it knows
the price of `amazon.nova-micro-v1:0`.
