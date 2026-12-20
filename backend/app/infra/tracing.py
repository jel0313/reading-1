"""
分散トレーシング（OpenTelemetry）。

1 つのリクエストが「API → DB → Redis → ワーカー」と渡り歩く様子を、
trace_id で 1 本の線として可視化する（Jaeger の UI: http://localhost:16686）。

OTEL_EXPORTER_OTLP_ENDPOINT が設定されている時だけ有効にする（未設定なら何もしない）。
"""
import logging

from fastapi import FastAPI

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def setup_tracing(app: FastAPI, service_name: str = "marketplace-api") -> None:
    endpoint = get_settings().otel_exporter_otlp_endpoint
    if not endpoint:
        return
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="/health/.*,/metrics")
    logger.info("tracing enabled", extra={"extra_fields": {"endpoint": endpoint}})
