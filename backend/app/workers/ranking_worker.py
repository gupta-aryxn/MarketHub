"""MarketHub Automated Homepage Ranking Engine Background Worker.

Runs periodically to recompute Trending Now, Popular Picks, and Featured Products
rankings using verified sales velocities and rating signals.

Key Guarantees:
- PostgreSQL Advisory Lock: Only one worker across multiple Uvicorn worker processes
  executes ranking recalculation at any time.
- Safe Connection Lifecycle: Lock is acquired and released on the same dedicated connection;
  connections and sessions are closed properly without leaking.
- Non-blocking: Long sleeps happen without holding any database transaction or session.
- Graceful Shutdown: Responds promptly to application termination signals.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

# Ensure backend directory is in path
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from app.db.session import SessionLocal  # noqa: E402
from app.services.ranking_service import (  # noqa: E402
    acquire_ranking_advisory_lock,
    refresh_homepage_rankings_cache,
    release_ranking_advisory_lock,
)

logger = logging.getLogger("markethub.ranking_worker")

_active_worker_instance: Optional[HomepageRankingWorker] = None


class HomepageRankingWorker:
    """Embedded background worker for periodic homepage ranking calculation."""

    def __init__(
        self,
        interval_seconds: Optional[float] = None,
        db_factory=SessionLocal,
    ):
        global _active_worker_instance
        if interval_seconds is None:
            # Default to 900 seconds (15 minutes); can be overridden via environment
            env_val = os.getenv("RANKING_WORKER_INTERVAL_SECONDS", "900")
            try:
                interval_seconds = float(env_val)
            except ValueError:
                interval_seconds = 900.0

        self.interval_seconds = max(5.0, float(interval_seconds))
        self.db_factory = db_factory
        self._stop_event = threading.Event()
        self.last_successful_run_at: Optional[datetime] = None
        self.last_attempt_at: Optional[datetime] = None
        self.last_run_duration_ms: float = 0.0
        self.last_error: Optional[str] = None
        self.run_count: int = 0
        self.success_count: int = 0
        _active_worker_instance = self

    def stop(self) -> None:
        """Signal the worker to stop processing."""
        logger.info("HomepageRankingWorker stop requested.")
        self._stop_event.set()

    @property
    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    def get_status(self) -> dict[str, Any]:
        """Return runtime diagnostic telemetry for health monitoring."""
        return {
            "worker": "HomepageRankingWorker",
            "interval_seconds": self.interval_seconds,
            "is_stopped": self.is_stopped,
            "run_count": self.run_count,
            "success_count": self.success_count,
            "last_attempt_at": self.last_attempt_at.isoformat() if self.last_attempt_at else None,
            "last_successful_run_at": self.last_successful_run_at.isoformat() if self.last_successful_run_at else None,
            "last_run_duration_ms": round(self.last_run_duration_ms, 2),
            "last_error": self.last_error,
        }

    def run_once(self) -> bool:
        """Execute a single atomic ranking refresh with advisory lock protection.
        Returns True if execution ran, False if skipped due to locked or error.
        """
        start_t = time.perf_counter()
        self.last_attempt_at = datetime.now(timezone.utc)
        self.run_count += 1
        db = self.db_factory()
        lock_acquired = False
        try:
            # 1. Attempt non-blocking advisory lock
            lock_acquired = acquire_ranking_advisory_lock(db)
            if not lock_acquired:
                logger.debug("Ranking advisory lock held by another process. Skipping execution.")
                return False

            logger.info("Ranking advisory lock acquired. Refreshing homepage rankings cache...")
            now = datetime.now(timezone.utc)

            # 1. Execute Phase 3 Trending Now Engine (Retention + Demand Aggregation + External Trends + Scoring)
            try:
                from app.services.trending_engine_service import trending_engine_service
                trending_summary = trending_engine_service.execute_trending_pipeline(db, now=now)
                logger.info("Phase 3 Trending Now Engine executed: status=%s, items=%s", trending_summary.get("status"), trending_summary.get("cached_items_count"))
            except Exception as t_exc:
                logger.error("Error executing Phase 3 Trending Now pipeline: %s", t_exc, exc_info=True)

            # 2. Refresh Popular Picks and Featured Products rankings
            stats = refresh_homepage_rankings_cache(db, now=now)
            logger.info("Homepage rankings refreshed successfully: %s", stats)

            self.last_successful_run_at = now
            self.last_run_duration_ms = (time.perf_counter() - start_t) * 1000.0
            self.success_count += 1
            self.last_error = None
            return True

        except Exception as exc:
            self.last_error = str(exc)
            self.last_run_duration_ms = (time.perf_counter() - start_t) * 1000.0
            logger.error("Error executing homepage ranking refresh: %s", exc, exc_info=True)
            db.rollback()
            return False

        finally:
            if lock_acquired:
                try:
                    release_ranking_advisory_lock(db)
                except Exception as rel_exc:
                    logger.warning("Error releasing ranking advisory lock: %s", rel_exc)
            db.close()

    def run_forever(self) -> None:
        """Main daemon loop running periodically until stopped."""
        logger.info(
            "HomepageRankingWorker started (interval=%.1fs).",
            self.interval_seconds,
        )

        # Optional initial run on startup with small jitter
        time.sleep(2.0)
        if not self._stop_event.is_set():
            self.run_once()

        while not self._stop_event.is_set():
            # Wait for interval or stop event in small increments
            for _ in range(int(self.interval_seconds)):
                if self._stop_event.is_set():
                    break
                time.sleep(1.0)

            if not self._stop_event.is_set():
                self.run_once()

        logger.info("HomepageRankingWorker stopped.")


def get_active_ranking_worker_status() -> dict[str, Any]:
    """Return runtime diagnostic telemetry for health monitoring."""
    if _active_worker_instance is not None:
        return _active_worker_instance.get_status()
    return {
        "worker": "HomepageRankingWorker",
        "status": "NOT_INITIALIZED",
        "interval_seconds": float(os.getenv("RANKING_WORKER_INTERVAL_SECONDS", "900")),
    }
