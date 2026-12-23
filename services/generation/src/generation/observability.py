"""RAG detail for ``/query`` traces, using Langfuse attribute names (ADR-0010).

Text is recorded only when content capture is on, and is always redacted.
When tracing is off, the spans are OpenTelemetry no-ops and nothing is computed.
"""

import json
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from typing import Literal

from opentelemetry import trace
from opentelemetry.trace import Span

from rag_contracts.generation import QueryRequest
from rag_contracts.search import SearchResultItem
from rag_guardrails.pii import redact_pii
from rag_providers.generation import GenerationResult

Outcome = Literal["answered", "no_context", "blocked_injection", "error"]

_tracer = trace.get_tracer("generation.observability")

_TYPE = "langfuse.observation.type"
_INPUT = "langfuse.observation.input"
_OUTPUT = "langfuse.observation.output"
_MODEL = "langfuse.observation.model.name"
_USAGE = "langfuse.observation.usage_details"
_METADATA = "langfuse.observation.metadata."


def _set_text(span: Span, attribute: str, text: str, capture: bool) -> None:
    """Record redacted text, only if capturing.

    Args:
        span: The span to annotate.
        attribute: Attribute name.
        text: Raw text; redacted here.
        capture: Whether content capture is on.
    """
    if capture and span.is_recording():
        span.set_attribute(attribute, json.dumps(redact_pii(text)))


@contextmanager
def _step(name: str, kind: str, text: str, capture: bool) -> Iterator[Span]:
    """Open a child span for one RAG step.

    Args:
        name: Span name.
        kind: Langfuse observation type.
        text: The step's input text.
        capture: Whether content capture is on.

    Yields:
        The open span.
    """
    with _tracer.start_as_current_span(name) as span:
        span.set_attribute(_TYPE, kind)
        _set_text(span, _INPUT, text, capture)
        yield span


def record_request(request: QueryRequest, capture: bool) -> None:
    """Describe the query on the request's server span.

    The outcome starts as ``error`` so that every failure path is labelled.

    Args:
        request: The incoming query.
        capture: Whether content capture is on.
    """
    span = trace.get_current_span()
    span.set_attribute(f"{_METADATA}top_k", request.top_k)
    span.set_attribute(f"{_METADATA}filter_count", len(request.filters))
    span.set_attribute(f"{_METADATA}outcome", "error")
    _set_text(span, _INPUT, request.question, capture)


def record_outcome(outcome: Outcome, answer: str | None, capture: bool) -> None:
    """Record how the query ended on the request's server span.

    Args:
        outcome: Final outcome.
        answer: The answer returned to the caller, if any.
        capture: Whether content capture is on.
    """
    span = trace.get_current_span()
    span.set_attribute(f"{_METADATA}outcome", outcome)
    if answer is not None:
        _set_text(span, _OUTPUT, answer, capture)


def retrieve_span(query: str, capture: bool) -> AbstractContextManager[Span]:
    """Open the span covering retrieval.

    Args:
        query: The search query.
        capture: Whether content capture is on.

    Returns:
        A context manager yielding the span.
    """
    return _step("retrieve", "retriever", query, capture)


def record_chunks(span: Span, items: list[SearchResultItem], capture: bool) -> None:
    """Record retrieved chunk ids and scores, plus texts if capturing.

    Args:
        span: The retrieval span.
        items: Retrieved chunks, best-first.
        capture: Whether content capture is on.
    """
    if not span.is_recording():
        return
    chunks = [
        {
            "chunk_id": str(item.chunk_id),
            "document_id": str(item.document_id),
            "score": item.score,
            **({"text": redact_pii(item.text)} if capture else {}),
        }
        for item in items
    ]
    span.set_attribute(_OUTPUT, json.dumps(chunks))


def generate_span(prompt: str, capture: bool) -> AbstractContextManager[Span]:
    """Open the span covering the model call.

    Args:
        prompt: The full grounded prompt.
        capture: Whether content capture is on.

    Returns:
        A context manager yielding the span.
    """
    return _step("generate", "generation", prompt, capture)


def record_generation(span: Span, result: GenerationResult, capture: bool) -> None:
    """Record the model id and token usage, plus the raw output if capturing.

    Args:
        span: The generation span.
        result: The provider's result.
        capture: Whether content capture is on.
    """
    span.set_attribute(_MODEL, result.model)
    span.set_attribute(
        _USAGE, json.dumps({"input": result.prompt_tokens, "output": result.completion_tokens})
    )
    _set_text(span, _OUTPUT, result.text, capture)
