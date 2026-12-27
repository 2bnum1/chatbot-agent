"""OpenTelemetry 链路追踪：OTLP 导出可选，默认安全降级为 NoOp。"""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_tracer(name: str = "enterprise-agent-platform"):
    settings = get_settings()
    if not settings.OTEL_ENABLED:
        from opentelemetry.trace import NoOpTracerProvider

        return NoOpTracerProvider().get_tracer(name)
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": settings.APP_NAME, "service.version": "0.1.0"}))
    try:
        exporter = OTLPSpanExporter(endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        logger.info("otel.otlp_connected", endpoint=settings.OTEL_EXPORTER_OTLP_ENDPOINT)
    except Exception as exc:  # noqa: BLE001
        logger.warning("otel.fallback_noop", reason=str(exc)[:200])
        from opentelemetry.trace import NoOpTracerProvider

        return NoOpTracerProvider().get_tracer(name)
    trace.set_tracer_provider(provider)
    return trace.get_tracer(name)


@contextmanager
def span(name: str, attributes: dict | None = None):
    tracer = get_tracer()
    with tracer.start_as_current_span(name) as active:
        for key, value in (attributes or {}).items():
            active.set_attribute(key, str(value))
        yield active
