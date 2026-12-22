"""Tests for Task 1: EMBEDDED_WORKERS_ENABLED gate and standalone WorkerRunner lifecycle."""

import os
import sys
import threading
import time
from unittest.mock import MagicMock, patch

from app import main as app_main
from app.workers.runner import WorkerRunner


def test_api_startup_skips_embedded_workers_when_disabled(monkeypatch):
    """When EMBEDDED_WORKERS_ENABLED=false, startup hooks must not spawn embedded worker threads."""
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("EMBEDDED_WORKERS_ENABLED", "false")
    monkeypatch.setenv("ENABLE_EMBEDDED_SEARCH_WORKER", "true")
    monkeypatch.setenv("ENABLE_EMBEDDED_RANKING_WORKER", "true")

    # Temporarily pretend pytest is not in sys.modules to test the env flag directly
    saved_pytest = sys.modules.pop("pytest", None)
    try:
        assert app_main._are_embedded_workers_enabled() is False

        with patch("app.main.threading.Thread") as mock_thread:
            app_main.startup_search_sync_worker()
            app_main.startup_homepage_ranking_worker()
            mock_thread.assert_not_called()
    finally:
        if saved_pytest is not None:
            sys.modules["pytest"] = saved_pytest


def test_api_startup_enables_embedded_workers_by_default(monkeypatch):
    """When EMBEDDED_WORKERS_ENABLED=true and not testing, embedded workers are allowed."""
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("EMBEDDED_WORKERS_ENABLED", "true")

    saved_pytest = sys.modules.pop("pytest", None)
    try:
        assert app_main._are_embedded_workers_enabled() is True
    finally:
        if saved_pytest is not None:
            sys.modules["pytest"] = saved_pytest


def test_worker_runner_starts_writes_heartbeat_isolates_errors_and_stops_cleanly(tmp_path):
    """WorkerRunner runs loops, isolates hook exceptions, writes heartbeat, and stops cleanly."""
    hb_file = tmp_path / "hb.txt"
    hook_calls = 0

    def flaky_hook():
        nonlocal hook_calls
        hook_calls += 1
        raise RuntimeError("Transient maintenance failure")

    runner = WorkerRunner(
        search_poll_interval=0.2,
        search_batch_size=5,
        ranking_interval_seconds=10.0,
        heartbeat_interval_seconds=0.1,
        heartbeat_file=str(hb_file),
        maintenance_interval_seconds=0.1,
        maintenance_hook=flaky_hook,
    )

    runner.search_worker.run_forever = MagicMock(side_effect=lambda: runner._stop_event.wait(0.5))
    runner.ranking_worker.run_forever = MagicMock(side_effect=lambda: runner._stop_event.wait(0.5))

    t = threading.Thread(target=runner.run_forever, kwargs={"install_signal_handlers": False}, daemon=True)
    t.start()

    # Wait briefly for heartbeat + flaky maintenance hook to execute
    deadline = time.time() + 3.0
    while time.time() < deadline and hook_calls == 0:
        time.sleep(0.05)

    runner.stop()
    t.join(timeout=3.0)

    assert not t.is_alive()
    assert runner.is_stopped is True
    assert os.path.exists(hb_file)
    assert runner.last_heartbeat_at is not None
    assert hook_calls >= 1
    runner.search_worker.run_forever.assert_called_once()
    runner.ranking_worker.run_forever.assert_called_once()
