import logging
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from src.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("monai.observability")


def setup_tracing() -> trace.Tracer:
    resource = Resource.create({"service.name": settings.otel_service_name})

    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)

    # SECURITY A02: use TLS for OTLP in production environments
    insecure = settings.app_env == "development"
    if insecure:
        logger.info("OTLP exporter running in insecure mode (development only)")

    exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_endpoint, insecure=insecure)
    processor = BatchSpanProcessor(exporter)
    provider.add_span_processor(processor)

    return trace.get_tracer(settings.otel_service_name)
