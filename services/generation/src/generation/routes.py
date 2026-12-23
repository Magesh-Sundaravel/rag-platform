"""HTTP routes for the generation service."""

from typing import Annotated

from fastapi import APIRouter, Depends

from generation.config import Settings
from generation.observability import (
    generate_span,
    record_chunks,
    record_generation,
    record_outcome,
    record_request,
    retrieve_span,
)
from generation.prompting import build_prompt, extract_citations
from generation.retrieval_client import RetrievalClient
from rag_common.exceptions import InvalidInputError
from rag_contracts.generation import QueryRequest, QueryResponse, Usage
from rag_contracts.search import SearchRequest
from rag_guardrails.pii import redact_pii
from rag_guardrails.prompt_injection import detect_prompt_injection
from rag_providers.factory import build_generation_provider
from rag_providers.generation import GenerationProvider

router = APIRouter(tags=["generation"])

_NO_CONTEXT_ANSWER = "I couldn't find any relevant information to answer this question."


def get_retrieval_client() -> RetrievalClient:
    """Build the configured retrieval HTTP client."""
    settings = Settings()
    return RetrievalClient(
        base_url=settings.retrieval_url,
        timeout=settings.request_timeout_seconds,
        retries=settings.retrieval_retries,
    )


def get_generation_provider() -> GenerationProvider:
    """Build the configured generation provider."""
    return build_generation_provider(Settings().generation_provider)


def get_trace_capture_content() -> bool:
    """Return whether traces may include redacted text (ADR-0010)."""
    return Settings().trace_capture_content


RetrievalClientDep = Annotated[RetrievalClient, Depends(get_retrieval_client)]
GenerationProviderDep = Annotated[GenerationProvider, Depends(get_generation_provider)]
CaptureDep = Annotated[bool, Depends(get_trace_capture_content)]


@router.post("/query")
async def query(
    request: QueryRequest,
    retrieval_client: RetrievalClientDep,
    generator: GenerationProviderDep,
    capture: CaptureDep,
) -> QueryResponse:
    """Answer a question grounded in retrieved chunks, with citations."""
    record_request(request, capture)
    if detect_prompt_injection(request.question):
        record_outcome("blocked_injection", None, capture)
        raise InvalidInputError("question was flagged as a potential prompt injection")

    with retrieve_span(request.question, capture) as span:
        search_response = await retrieval_client.search(
            SearchRequest(query=request.question, top_k=request.top_k, filters=request.filters)
        )
        record_chunks(span, search_response.items, capture)
    if not search_response.items:
        record_outcome("no_context", _NO_CONTEXT_ANSWER, capture)
        return QueryResponse(
            answer=_NO_CONTEXT_ANSWER,
            citations=[],
            usage=Usage(prompt_tokens=0, completion_tokens=0),
        )

    prompt = build_prompt(request.question, search_response.items)
    with generate_span(prompt, capture) as span:
        result = await generator.generate(prompt)
        record_generation(span, result, capture)
    citations = extract_citations(result.text, search_response.items)
    answer = redact_pii(result.text)
    record_outcome("answered", answer, capture)
    return QueryResponse(
        answer=answer,
        citations=citations,
        usage=Usage(prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens),
    )
