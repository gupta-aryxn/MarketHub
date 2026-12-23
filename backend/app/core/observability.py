"""OpenTelemetry tracing and Prometheus metrics instrumentation for MarketHub."""

from __future__ import annotations

import logging
import os
from typing import Any

from app.core.config import METRICS_ENABLED, OTEL_ENABLED, OTEL_EXPORTER_OTLP_ENDPOINT, OTEL_SERVICE_NAME

logger = logging.getLogger("markethub.observability")

_otel_initialized = False
_metrics_initialized = False

try:
    from prometheus_client import Counter, Gauge

    SEARCH_FALLBACK_COUNTER = Counter(
        "markethub_search_fallback_total",
        "Total times hybrid search fell back to PostgreSQL",
    )
    OUTBOX_EVENTS_COUNTER = Counter(
        "markethub_outbox_events_total",
        "Total search sync outbox events processed",
        ["status"],
    )
    OUTBOX_PENDING_GAUGE = Gauge(
        "markethub_outbox_pending_gauge",
        "Current count of PENDING search sync outbox jobs",
    )
    OUTBOX_DEAD_GAUGE = Gauge(
        "markethub_outbox_dead_gauge",
        "Current count of DEAD search sync outbox jobs",
    )
    SSE_ACTIVE_CONNECTIONS = Gauge(
        "markethub_sse_active_connections",
        "Current active SSE client connections",
    )
    CACHE_OPS_COUNTER = Counter(
        "markethub_cache_ops_total",
        "Redis cache operations by outcome",
        ["operation"],
    )
except Exception:  # pragma: no cover - fallback when prometheus_client is absent
    SEARCH_FALLBACK_COUNTER = None
    OUTBOX_EVENTS_COUNTER = None
    OUTBOX_PENDING_GAUGE = None
    OUTBOX_DEAD_GAUGE = None
    SSE_ACTIVE_CONNECTIONS = None
    CACHE_OPS_COUNTER = None


def record_cache_op(operation: str) -> None:
    try:
        if CACHE_OPS_COUNTER is not None:
            CACHE_OPS_COUNTER.labels(operation=operation).inc()
    except Exception:
        pass


def record_search_fallback() -> None:
    try:
        if SEARCH_FALLBACK_COUNTER is not None:
            SEARCH_FALLBACK_COUNTER.inc()
    except Exception:
        pass


def record_outbox_event(status: str) -> None:
    try:
        if OUTBOX_EVENTS_COUNTER is not None:
            OUTBOX_EVENTS_COUNTER.labels(status=status).inc()
    except Exception:
        pass


def set_outbox_gauges(pending: int, dead: int) -> None:
    try:
        if OUTBOX_PENDING_GAUGE is not None:
            OUTBOX_PENDING_GAUGE.set(max(0, int(pending)))
        if OUTBOX_DEAD_GAUGE is not None:
            OUTBOX_DEAD_GAUGE.set(max(0, int(dead)))
    except Exception:
        pass


def inc_sse_connections() -> None:
    try:
        if SSE_ACTIVE_CONNECTIONS is not None:
            SSE_ACTIVE_CONNECTIONS.inc()
    except Exception:
        pass


def dec_sse_connections() -> None:
    try:
        if SSE_ACTIVE_CONNECTIONS is not None:
            SSE_ACTIVE_CONNECTIONS.dec()
    except Exception:
        pass


def get_active_trace_id() -> str | None:
    """Return hex trace_id of the active OpenTelemetry span if tracing is active."""
    try:
        from opentelemetry import trace

        span = trace.get_current_span()
        ctx = span.get_span_context() if span else None
        if ctx and ctx.is_valid:
            return format(ctx.trace_id, "032x")
    except Exception:
        pass
    return None


def setup_metrics(app: Any) -> bool:
    """Mount Prometheus FastAPI instrumentator and /metrics endpoint."""
    global _metrics_initialized
    if _metrics_initialized:
        return True
    is_prod = os.getenv("ENVIRONMENT", "development").strip().lower() == "production"
    default_enabled = "false" if is_prod else ("true" if METRICS_ENABLED else "false")
    enabled = os.getenv("METRICS_ENABLED", default_enabled).lower() in ("true", "1", "yes")
    if os.getenv("TESTING") or not enabled:
        return False

    try:
        from prometheus_fastapi_instrumentator import Instrumentator

        instrumentator = Instrumentator(
            should_group_status_codes=True,
            should_ignore_untemplated=True,
            excluded_handlers=["/metrics", "/"],
        )
        instrumentator.instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
        _metrics_initialized = True
        logger.info("Prometheus /metrics endpoint enabled.")
        return True
    except Exception as exc:
        logger.warning("Prometheus instrumentation skipped: %s", exc)
        return False


def setup_observability(
    app: Any = None,
    engine: Any = None,
    service_name: str | None = None,
) -> bool:
    """Initialize OpenTelemetry tracing when OTEL_ENABLED=true outside TESTING."""
    global _otel_initialized
    if os.getenv("TESTING"):
        return False
    enabled = os.getenv("OTEL_ENABLED", "true" if OTEL_ENABLED else "false").lower() in ("true", "1", "yes")
    if not enabled:
        return False
    if _otel_initialized:
        return True

    svc = service_name or os.getenv("OTEL_SERVICE_NAME", OTEL_SERVICE_NAME)
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", OTEL_EXPORTER_OTLP_ENDPOINT)

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": svc})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=endpoint, timeout=2.0)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

        if app is not None:
            try:
                from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

                FastAPIInstrumentor.instrument_app(app, excluded_urls="/metrics")
            except Exception as exc:
                logger.warning("FastAPI OTel instrumentation skipped: %s", exc)

        if engine is not None:
            try:
                from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

                SQLAlchemyInstrumentor().instrument(engine=engine)
            except Exception as exc:
                logger.warning("SQLAlchemy OTel instrumentation skipped: %s", exc)

        try:
            from opentelemetry.instrumentation.redis import RedisInstrumentor

            RedisInstrumentor().instrument()
        except Exception:
            pass

        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().instrument()
        except Exception:
            pass

        _otel_initialized = True
        logger.info("OpenTelemetry tracing initialized for %s -> %s", svc, endpoint)
        return True
    except Exception as exc:
        logger.warning("OpenTelemetry setup failed (failing open): %s", exc)
        return False
