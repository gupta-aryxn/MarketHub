"""Standalone MarketHub Background Worker Runner.

Runs SearchSyncWorker, HomepageRankingWorker, and periodic maintenance hooks
in a dedicated process (outside the FastAPI API server), with graceful
SIGINT/SIGTERM shutdown, per-loop exception isolation, and heartbeat updates.

Usage:
    python -m app.workers.runner
"""

from __future__ import annotations

import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

# Ensure backend directory is in sys.path
_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.core.config import WORKER_HEARTBEAT_FILE  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.services.privacy_service import (  # noqa: E402
    anonymize_old_admin_audit_logs,
    purge_expired_auth_tokens,
)
from app.workers.ranking_worker import HomepageRankingWorker  # noqa: E402
from app.workers.search_sync_worker import SearchSyncWorker  # noqa: E402

logger = logging.getLogger("markethub.worker_runner")


class WorkerRunner:
    """Coordinated runner for all standalone MarketHub background loops."""

    def __init__(
        self,
        *,
        search_poll_interval: float = 1.0,
        search_batch_size: int = 20,
        ranking_interval_seconds: float | None = None,
        heartbeat_interval_seconds: float = 10.0,
        heartbeat_file: str = WORKER_HEARTBEAT_FILE,
        maintenance_interval_seconds: float = 300.0,
        maintenance_hook: Callable[[], Any] | None = None,
        privacy_cleanup_interval_seconds: float | None = None,
        token_retention_days: int | None = None,
        audit_retention_days: int | None = None,
        db_factory=SessionLocal,
    ) -> None:
        self._stop_event = threading.Event()
        self.heartbeat_interval_seconds = max(0.05, float(heartbeat_interval_seconds))
        self.heartbeat_file = heartbeat_file
        self.maintenance_interval_seconds = max(0.05, float(maintenance_interval_seconds))
        self.maintenance_hook = maintenance_hook
        raw_priv_interval = (
            privacy_cleanup_interval_seconds
            if privacy_cleanup_interval_seconds is not None
            else float(os.getenv("PRIVACY_CLEANUP_INTERVAL_SECONDS", "86400"))
        )
        self.privacy_cleanup_interval_seconds = max(0.05, float(raw_priv_interval))
        self.token_retention_days = max(
            0,
            int(
                token_retention_days
                if token_retention_days is not None
                else os.getenv("AUTH_TOKEN_RETENTION_DAYS", "30")
            ),
        )
        self.audit_retention_days = max(
            0,
            int(
                audit_retention_days
                if audit_retention_days is not None
                else os.getenv("ADMIN_AUDIT_IP_RETENTION_DAYS", "90")
            ),
        )
        self.db_factory = db_factory

        self.search_worker = SearchSyncWorker(
            poll_interval=search_poll_interval,
            batch_size=search_batch_size,
            db_factory=db_factory,
        )
        self.ranking_worker = HomepageRankingWorker(
            interval_seconds=ranking_interval_seconds,
            db_factory=db_factory,
        )
        self._threads: list[threading.Thread] = []
        self.last_heartbeat_at: datetime | None = None

    @property
    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    def stop(self, *_args: Any) -> None:
        """Signal all managed workers and loops to stop gracefully."""
        if not self._stop_event.is_set():
            logger.info("WorkerRunner shutdown requested; stopping child workers...")
            self._stop_event.set()
            self.search_worker.stop()
            self.ranking_worker.stop()

    def _write_heartbeat(self) -> None:
        now = datetime.now(timezone.utc)
        self.last_heartbeat_at = now
        try:
            parent = os.path.dirname(self.heartbeat_file)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self.heartbeat_file, "w", encoding="utf-8") as fh:
                fh.write(now.isoformat())
        except Exception as exc:
            logger.warning("Failed to update worker heartbeat file %s: %s", self.heartbeat_file, exc)

    def _run_search_loop(self) -> None:
        try:
            self.search_worker.run_forever()
        except Exception:
            logger.exception("Unhandled exception in SearchSyncWorker loop")

    def _run_ranking_loop(self) -> None:
        try:
            self.ranking_worker.run_forever()
        except Exception:
            logger.exception("Unhandled exception in HomepageRankingWorker loop")

    def _run_maintenance_tick(self) -> None:
        if self.maintenance_hook is None:
            return
        try:
            self.maintenance_hook()
        except Exception:
            logger.exception("Unhandled exception in WorkerRunner maintenance hook")

    def run_privacy_maintenance(self) -> dict[str, int]:
        """Run periodic GDPR/DPDP token purge and admin audit IP/UA anonymization safely."""
        summary: dict[str, int] = {
            "verification_codes_deleted": 0,
            "password_reset_tokens_deleted": 0,
            "admin_audit_logs_anonymized": 0,
        }
        db = self.db_factory()
        try:
            try:
                token_res = purge_expired_auth_tokens(db, retention_days=self.token_retention_days)
                summary["verification_codes_deleted"] = token_res.get("verification_codes_deleted", 0)
                summary["password_reset_tokens_deleted"] = token_res.get("password_reset_tokens_deleted", 0)
            except Exception:
                db.rollback()
                logger.exception("Privacy maintenance failed during purge_expired_auth_tokens")

            try:
                summary["admin_audit_logs_anonymized"] = anonymize_old_admin_audit_logs(
                    db,
                    retention_days=self.audit_retention_days,
                )
            except Exception:
                db.rollback()
                logger.exception("Privacy maintenance failed during anonymize_old_admin_audit_logs")
        finally:
            db.close()

        logger.info(
            "Privacy maintenance completed: vc_deleted=%d reset_deleted=%d audit_anonymized=%d",
            summary["verification_codes_deleted"],
            summary["password_reset_tokens_deleted"],
            summary["admin_audit_logs_anonymized"],
        )
        return summary

    def start_background_threads(self) -> None:
        """Start worker child threads."""
        search_thread = threading.Thread(
            target=self._run_search_loop,
            daemon=True,
            name="StandaloneSearchSyncWorker",
        )
        ranking_thread = threading.Thread(
            target=self._run_ranking_loop,
            daemon=True,
            name="StandaloneHomepageRankingWorker",
        )
        self._threads = [search_thread, ranking_thread]
        for t in self._threads:
            t.start()

    def run_forever(self, *, install_signal_handlers: bool = True) -> None:
        """Start all worker loops and block until SIGINT/SIGTERM or stop()."""
        if install_signal_handlers and threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, self.stop)
            if hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, self.stop)

        logger.info("Starting MarketHub standalone WorkerRunner...")
        self._write_heartbeat()
        self.start_background_threads()

        next_maintenance_at = time.monotonic() + self.maintenance_interval_seconds
        next_privacy_cleanup_at = time.monotonic() + self.privacy_cleanup_interval_seconds
        try:
            while not self._stop_event.is_set():
                self._write_heartbeat()
                now_mono = time.monotonic()
                if now_mono >= next_maintenance_at:
                    self._run_maintenance_tick()
                    next_maintenance_at = now_mono + self.maintenance_interval_seconds
                if now_mono >= next_privacy_cleanup_at:
                    self.run_privacy_maintenance()
                    next_privacy_cleanup_at = now_mono + self.privacy_cleanup_interval_seconds
                self._stop_event.wait(timeout=self.heartbeat_interval_seconds)
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        """Ensure all worker threads stop and database connections are disposed."""
        self.stop()
        for t in self._threads:
            t.join(timeout=5.0)
        try:
            engine.dispose()
        except Exception as exc:
            logger.warning("Error disposing SQLAlchemy engine during worker shutdown: %s", exc)
        logger.info("MarketHub WorkerRunner stopped cleanly.")


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    from app.core.observability import setup_observability

    setup_observability(engine=engine, service_name="markethub-worker")
    runner = WorkerRunner()
    runner.run_forever(install_signal_handlers=True)


if __name__ == "__main__":
    main()
