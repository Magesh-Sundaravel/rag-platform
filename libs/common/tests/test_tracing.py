"""Tests for OpenTelemetry tracing setup (ADR-0008: gated on exporter config)."""

from unittest.mock import patch

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from rag_common.app_factory import create_app
from rag_common.config import BaseServiceSettings
from rag_common.tracing import ContentFreeExporter, configure_tracing


def test_no_op_without_endpoint() -> None:
    settings = BaseServiceSettings(service_name="test-service")
    with patch("rag_common.tracing.trace.set_tracer_provider") as set_provider:
        configure_tracing(settings)
    set_provider.assert_not_called()


def test_installs_provider_and_httpx_instrumentation_with_endpoint() -> None:
    settings = BaseServiceSettings(
        service_name="test-service", otel_exporter_endpoint="http://collector:4318/v1/traces"
    )
    with (
        patch("rag_common.tracing.trace.set_tracer_provider") as set_provider,
        patch("rag_common.tracing.OTLPSpanExporter") as exporter_cls,
        patch("opentelemetry.instrumentation.httpx.HTTPXClientInstrumentor") as instrumentor_cls,
    ):
        configure_tracing(settings)

    exporter_cls.assert_called_once_with(endpoint="http://collector:4318/v1/traces")
    set_provider.assert_called_once()
    instrumentor_cls.return_value.instrument.assert_called_once()


def test_exporter_strips_exception_content_but_keeps_type() -> None:
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(ContentFreeExporter(memory)))
    tracer = provider.get_tracer("test")

    with (
        pytest.raises(RuntimeError),
        tracer.start_as_current_span("parent"),
        tracer.start_as_current_span("child", attributes={"kept": "yes"}),
    ):
        raise RuntimeError("secret prompt")

    child, parent = memory.get_finished_spans()
    assert child.attributes == {"kept": "yes", "error.type": "RuntimeError"}
    assert child.parent is not None and parent.context is not None
    assert child.parent.span_id == parent.context.span_id
    assert child.status.status_code is trace.StatusCode.ERROR
    assert child.start_time is not None and child.end_time is not None
    assert "secret prompt" not in child.to_json() + parent.to_json()


def test_exporter_delegates_flush_and_shutdown() -> None:
    memory = InMemorySpanExporter()
    exporter = ContentFreeExporter(memory)
    assert exporter.force_flush()
    with patch.object(memory, "shutdown") as shutdown:
        exporter.shutdown()
    shutdown.assert_called_once()


async def test_app_traces_requests_but_not_health_checks() -> None:
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    with patch("opentelemetry.trace.get_tracer_provider", return_value=provider):
        app = create_app(BaseServiceSettings(service_name="test-service"), title="Test")

        @app.get("/documents/ready-report")
        async def report() -> dict[str, str]:
            return {}

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for path in ("/health", "/ready", "/documents/ready-report"):
                assert (await client.get(path)).status_code == 200

    assert [s.name for s in memory.get_finished_spans()] == ["GET /documents/ready-report"]
