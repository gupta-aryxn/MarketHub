"""Tests for Task 3: Prometheus /metrics endpoint, custom domain metrics, and OTel fail-open."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import observability


def test_setup_observability_is_noop_when_testing_or_disabled(monkeypatch):
    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("OTEL_ENABLED", "true")
    assert observability.setup_observability() is False

    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("OTEL_ENABLED", "false")
    assert observability.setup_observability() is False


def test_custom_metrics_helpers_are_safe():
    observability.record_cache_op("hit")
    observability.record_cache_op("miss")
    observability.record_search_fallback()
    observability.record_outbox_event("processed")
    observability.set_outbox_gauges(3, 1)
    observability.inc_sse_connections()
    observability.dec_sse_connections()
    # Active trace id returns None or hex string cleanly without raising
    tid = observability.get_active_trace_id()
    assert tid is None or isinstance(tid, str)


def test_metrics_endpoint_exposes_custom_prometheus_metrics(monkeypatch):
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("METRICS_ENABLED", "true")

    test_app = FastAPI()
    # Reset guard for isolated test app
    prev = observability._metrics_initialized
    observability._metrics_initialized = False
    try:
        ok = observability.setup_metrics(test_app)
        assert ok is True
        client = TestClient(test_app)
        res = client.get("/metrics")
        assert res.status_code == 200
        body = res.text
        assert "markethub_search_fallback_total" in body
        assert "markethub_outbox_events_total" in body
        assert "markethub_outbox_pending_gauge" in body
        assert "markethub_outbox_dead_gauge" in body
        assert "markethub_sse_active_connections" in body
        assert "markethub_cache_ops_total" in body
    finally:
        observability._metrics_initialized = prev
