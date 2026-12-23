"""OpenTelemetry tracing setup, gated on an exporter endpoint (ADR-0008).

Every service always instruments its FastAPI app (cheap, no-op without a
real exporter). Actually exporting spans, and propagating trace context
over outbound ``httpx`` calls, only happens when
``RAG_OTEL_EXPORTER_ENDPOINT`` is set — the local/CI default is OpenTelemetry's
built-in no-op ``TracerProvider``: no thread, no network, no test noise.

Exception messages and stack traces are stripped before export, since they can
contain prompts or SQL parameters (ADR-0010).
"""

from collections.abc import Sequence

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import Status

from rag_common.config import BaseServiceSettings


def _strip(span: ReadableSpan) -> ReadableSpan:
    """Copy a span without its events and status description.

    Args:
        span: The finished span.

    Returns:
        The copy, with any recorded exception's type kept as ``error.type``.
    """
    attributes = dict(span.attributes or {})
    for event in span.events:
        if event.name == "exception" and event.attributes:
            attributes["error.type"] = event.attributes["exception.type"]
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=attributes,
        links=span.links,
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class ContentFreeExporter(SpanExporter):
    """Drops span events and status descriptions before exporting (ADR-0010)."""

    def __init__(self, inner: SpanExporter) -> None:
        """Wrap the exporter that does the sending.

        Args:
            inner: Exporter that receives the stripped spans.
        """
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Export stripped copies of the spans."""
        return self._inner.export([_strip(span) for span in spans])

    def shutdown(self) -> None:
        """Shut down the wrapped exporter."""
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Flush the wrapped exporter."""
        return self._inner.force_flush(timeout_millis)


def configure_tracing(settings: BaseServiceSettings) -> None:
    """Install a real tracer provider and httpx instrumentation, if configured.

    Args:
        settings: The service settings; ``otel_exporter_endpoint`` gates
            whether tracing does anything at all.
    """
    if not settings.otel_exporter_endpoint:
        return
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

    resource = Resource.create({"service.name": settings.service_name})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_endpoint)
    provider.add_span_processor(BatchSpanProcessor(ContentFreeExporter(exporter)))
    trace.set_tracer_provider(provider)
    HTTPXClientInstrumentor().instrument()
