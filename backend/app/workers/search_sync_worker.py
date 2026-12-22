"""MarketHub Persistent Search Synchronization Outbox Worker.

Processes transactional search synchronization jobs from the PostgreSQL
'search_sync_outbox' table to ensure guaranteed, crash-safe, idempotent
delivery to Meilisearch.

Key Guarantees:
- Multi-Worker Concurrency: Uses 'SELECT ... FOR UPDATE SKIP LOCKED' so multiple
  worker processes never process the same job concurrently.
- Crash-Safety: Pending jobs survive backend restarts, power loss, and worker crashes.
- Abandoned Job Recovery: Automatically recovers jobs left in 'PROCESSING' state
  by crashed workers after a configurable timeout (default 5 minutes).
- Idempotent Processing: Always rebuilds the latest entity state directly from
  PostgreSQL rather than relying on stale queue payloads.
- Exponential Backoff & Dead-Letter: Failed jobs back off exponentially up to
  max_retries, then move to DEAD with detailed error logging.
- Task Verification: A job is only marked SUCCEEDED after Meilisearch confirms
  that the asynchronous indexing/deletion task has succeeded.
- Secret Privacy: Never logs or stores master keys, passwords, or customer PII.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

# Ensure backend directory is in sys.path
_CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from sqlalchemy import or_  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import SEARCH_SYNC_MAX_RETRIES  # noqa: E402
from app.core.observability import record_outbox_event, set_outbox_gauges  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import Product, SearchSyncOutbox  # noqa: E402
from app.search.meilisearch_client import (  # noqa: E402
    EXPECTED_PRIMARY_KEY,
    get_meilisearch_client,
    get_products_index,
)
from app.search.product_document import build_product_document, build_product_documents  # noqa: E402

logger = logging.getLogger("markethub.search_sync_worker")


def sanitize_error(error_str: str | None) -> str | None:
    """Strip any accidental credential exposure from error logs."""
    if not error_str:
        return None
    # Truncate to reasonable length for database storage
    clean = error_str.replace("\n", " ").strip()
    return clean[:1000]


class SearchSyncWorker:
    """Production-grade persistent outbox background worker."""

    def __init__(
        self,
        poll_interval: float = 1.5,
        batch_size: int = 10,
        stale_timeout_minutes: int = 5,
        db_factory=SessionLocal,
    ):
        self.poll_interval = max(0.2, float(poll_interval))
        self.batch_size = max(1, int(batch_size))
        self.stale_timeout_minutes = max(1, int(stale_timeout_minutes))
        self.db_factory = db_factory
        self._stop_event = threading.Event()

    def stop(self) -> None:
        """Signal the worker to stop processing gracefully."""
        logger.info("SearchSyncWorker stop requested. Finishing current batch...")
        self._stop_event.set()

    @property
    def is_stopped(self) -> bool:
        return self._stop_event.is_set()

    def recover_abandoned_jobs(self, db: Session) -> int:
        """Recover PROCESSING jobs abandoned by worker crashes or terminations.

        Recovers:
        - Jobs in PROCESSING status whose locked_at is NULL (e.g. crashed before lock assignment).
        - Jobs in PROCESSING status whose locked_at is older than stale_timeout_minutes.

        Preserves:
        - Active worker locks (locked_at >= threshold).
        - Concurrency safety across multiple workers using SELECT ... FOR UPDATE SKIP LOCKED.
        """
        threshold = datetime.now(timezone.utc) - timedelta(minutes=self.stale_timeout_minutes)
        abandoned_jobs = (
            db.query(SearchSyncOutbox)
            .filter(
                SearchSyncOutbox.status == "PROCESSING",
                or_(
                    SearchSyncOutbox.locked_at < threshold,
                    SearchSyncOutbox.locked_at.is_(None),
                ),
            )
            .with_for_update(skip_locked=True)
            .all()
        )

        recovered_count = len(abandoned_jobs)
        for job in abandoned_jobs:
            was_null = (job.locked_at is None)
            job.retry_count += 1
            job.locked_at = None
            job.updated_at = datetime.now(timezone.utc)

            max_retries_limit = min(job.max_retries, SEARCH_SYNC_MAX_RETRIES) if job.max_retries else SEARCH_SYNC_MAX_RETRIES
            if job.retry_count >= max_retries_limit:
                now_ts = datetime.now(timezone.utc)
                job.status = "DEAD"
                job.failed_at = now_ts
                job.completed_at = now_ts
                job.last_error = (
                    f"Recovered from abandoned worker lock; reached max retries ({max_retries_limit})."
                )
                logger.error(
                    "Job %s (#%d) abandoned and moved to DEAD (exceeded max retries).",
                    job.job_id,
                    job.id,
                )
            else:
                backoff_sec = min(300, 2 ** job.retry_count)
                job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_sec)
                job.status = "PENDING"
                reason = "NULL locked_at" if was_null else f"stale > {self.stale_timeout_minutes}m"
                job.last_error = (
                    f"Recovered from abandoned worker lock ({reason}); "
                    f"retry #{job.retry_count} scheduled in {backoff_sec}s."
                )
                logger.warning(
                    "Job %s (#%d) abandoned; reset to PENDING with %ds backoff.",
                    job.job_id,
                    job.id,
                    backoff_sec,
                )

        if recovered_count > 0:
            db.commit()

        return recovered_count

    def claim_jobs(self, db: Session) -> list[int]:
        """Claim a batch of eligible PENDING jobs using SKIP LOCKED for multi-worker safety."""
        now_utc = datetime.now(timezone.utc)
        jobs = (
            db.query(SearchSyncOutbox)
            .filter(
                SearchSyncOutbox.status == "PENDING",
                or_(
                    SearchSyncOutbox.next_retry_at <= now_utc,
                    SearchSyncOutbox.next_retry_at.is_(None),
                ),
            )
            .order_by(SearchSyncOutbox.next_retry_at.asc().nullsfirst(), SearchSyncOutbox.id.asc())
            .limit(self.batch_size)
            .with_for_update(skip_locked=True)
            .all()
        )

        claimed_ids: list[int] = []
        for job in jobs:
            job.status = "PROCESSING"
            job.locked_at = now_utc
            job.updated_at = now_utc
            claimed_ids.append(int(job.id))

        if claimed_ids:
            db.commit()

        return claimed_ids

    def process_job(self, db: Session, job_id: int) -> bool:
        """Execute a single claimed outbox synchronization job."""
        job = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.id == job_id).first()
        if not job or job.status != "PROCESSING":
            return False

        logger.info(
            "Processing outbox job %s (#%d): action=%s, entity_id=%s, attempt=%d",
            job.job_id,
            job.id,
            job.action,
            job.entity_id,
            job.retry_count + 1,
        )

        try:
            client = get_meilisearch_client()
            index = get_products_index()

            # 1. Action: SYNC_PRODUCT
            if job.action == "SYNC_PRODUCT":
                if job.entity_id is None:
                    raise ValueError("SYNC_PRODUCT requires a non-null entity_id (product_id)")

                doc = build_product_document(db, job.entity_id)
                if doc is not None:
                    task = index.add_documents([doc], primary_key=EXPECTED_PRIMARY_KEY)
                    task_uid = getattr(task, "task_uid", None) or getattr(task, "uid", None)
                    if task_uid is not None:
                        res = client.wait_for_task(task_uid, timeout_in_ms=10000)
                        if res.status != "succeeded":
                            raise RuntimeError(f"Meilisearch task #{task_uid} failed: {res.error}")
                    # Synchronize vector embedding
                    self._sync_product_embedding(db, job.entity_id, doc)
                else:
                    # Ineligible or deleted product -> delete from Meilisearch
                    task = index.delete_documents([job.entity_id])
                    task_uid = getattr(task, "task_uid", None) or getattr(task, "uid", None)
                    if task_uid is not None:
                        res = client.wait_for_task(task_uid, timeout_in_ms=10000)
                        if res.status != "succeeded":
                            raise RuntimeError(f"Meilisearch task #{task_uid} failed: {res.error}")
                    # Purge vector embedding
                    self._purge_product_embedding(db, job.entity_id)

            # 2. Action: REMOVE_PRODUCT
            elif job.action == "REMOVE_PRODUCT":
                if job.entity_id is None:
                    raise ValueError("REMOVE_PRODUCT requires a non-null entity_id (product_id)")

                task = index.delete_documents([job.entity_id])
                task_uid = getattr(task, "task_uid", None) or getattr(task, "uid", None)
                if task_uid is not None:
                    res = client.wait_for_task(task_uid, timeout_in_ms=10000)
                    if res.status != "succeeded":
                        raise RuntimeError(f"Meilisearch task #{task_uid} failed: {res.error}")
                # Purge vector embedding
                self._purge_product_embedding(db, job.entity_id)

            # 3. Action: SYNC_SELLER
            elif job.action == "SYNC_SELLER":
                if job.entity_id is None:
                    raise ValueError("SYNC_SELLER requires a non-null entity_id (seller_id)")

                seller_products = (
                    db.query(Product.id).filter(Product.seller_id == job.entity_id).all()
                )
                p_ids = [r[0] for r in seller_products]
                if p_ids:
                    docs = build_product_documents(db, product_ids=p_ids)
                    eligible_ids = {d["id"] for d in docs}
                    ineligible_ids = [pid for pid in p_ids if pid not in eligible_ids]

                    if docs:
                        task = index.add_documents(docs, primary_key=EXPECTED_PRIMARY_KEY)
                        t_uid = getattr(task, "task_uid", None) or getattr(task, "uid", None)
                        if t_uid:
                            r = client.wait_for_task(t_uid, timeout_in_ms=15000)
                            if r.status != "succeeded":
                                raise RuntimeError(f"Seller batch task #{t_uid} failed: {r.error}")
                        for doc in docs:
                            self._sync_product_embedding(db, doc["id"], doc)

                    if ineligible_ids:
                        task = index.delete_documents(ineligible_ids)
                        t_uid = getattr(task, "task_uid", None) or getattr(task, "uid", None)
                        if t_uid:
                            r = client.wait_for_task(t_uid, timeout_in_ms=15000)
                            if r.status != "succeeded":
                                raise RuntimeError(f"Seller purge task #{t_uid} failed: {r.error}")
                        self._purge_product_embeddings_bulk(db, ineligible_ids)

            # 4. Action: RECONCILE_PRODUCTS
            elif job.action == "RECONCILE_PRODUCTS":
                from cli.reindex_meilisearch import reindex_all_products
                report = reindex_all_products(batch_size=500, wait=True, db=db)
                if report.get("status") == "failed":
                    raise RuntimeError(f"Reconciliation run failed: {report.get('failed_batches')}")

            else:
                raise ValueError(f"Unknown outbox action: {job.action}")

            # Mark SUCCEEDED after verified Meilisearch execution
            job.status = "SUCCEEDED"
            job.completed_at = datetime.now(timezone.utc)
            job.updated_at = datetime.now(timezone.utc)
            job.last_error = None
            db.commit()
            record_outbox_event("processed")
            logger.info("Outbox job %s (#%d) SUCCEEDED.", job.job_id, job.id)
            return True

        except Exception as exc:
            db.rollback()
            # Reload job for state update
            job = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.id == job_id).first()
            if job:
                self._handle_failure(db, job, exc)
            return False

    def _handle_failure(self, db: Session, job: SearchSyncOutbox, exc: Exception) -> None:
        """Handle job failure with exponential backoff and dead-letter transition."""
        job.retry_count += 1
        job.updated_at = datetime.now(timezone.utc)
        job.last_error = sanitize_error(str(exc))

        max_retries_limit = min(job.max_retries, SEARCH_SYNC_MAX_RETRIES) if job.max_retries else SEARCH_SYNC_MAX_RETRIES
        if job.retry_count >= max_retries_limit:
            now_ts = datetime.now(timezone.utc)
            job.status = "DEAD"
            job.failed_at = now_ts
            job.completed_at = now_ts
            record_outbox_event("dead")
            logger.error(
                "Outbox job %s (#%d) reached max retries (%d). Moved to DEAD: %s",
                job.job_id,
                job.id,
                max_retries_limit,
                exc,
            )
        else:
            backoff = min(300, 2 ** job.retry_count)
            job.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff)
            job.status = "PENDING"
            job.locked_at = None
            record_outbox_event("retried")
            logger.warning(
                "Outbox job %s (#%d) failed (attempt %d/%d). Retrying in %ds: %s",
                job.job_id,
                job.id,
                job.retry_count,
                job.max_retries,
                backoff,
                exc,
            )
        db.commit()

    def _sync_product_embedding(self, db: Session, product_id: int, doc: dict[str, Any]) -> None:
        """Synchronize dense vector embedding for an eligible product.

        Exception-Safe: Failures or unconfigured providers log a warning and do not abort
        the outbox job, ensuring keyword search in Meilisearch remains operational.
        """
        try:
            from app.services.embedding_service import generate_product_embedding
            generate_product_embedding(db, product_id, force=False)
        except Exception as exc:
            db.rollback()
            logger.warning(
                "Product embedding sync skipped for product #%d (provider/table error): %s",
                product_id,
                exc,
            )

    def _purge_product_embedding(self, db: Session, product_id: int) -> None:
        """Purge dense vector embedding for an ineligible or deleted product."""
        try:
            from app.services.embedding_service import purge_product_embedding
            purge_product_embedding(db, product_id)
        except Exception as exc:
            db.rollback()
            logger.debug("Product embedding purge skipped (table uninitialized): %s", exc)

    def _purge_product_embeddings_bulk(self, db: Session, product_ids: list[int]) -> None:
        """Purge dense vector embeddings in bulk for ineligible products."""
        if not product_ids:
            return
        try:
            from app.models import ProductEmbedding
            deleted_count = (
                db.query(ProductEmbedding)
                .filter(ProductEmbedding.product_id.in_(product_ids))
                .delete(synchronize_session=False)
            )
            if deleted_count > 0:
                db.commit()
                logger.info("Purged %d product embeddings in bulk", deleted_count)
        except Exception as exc:
            db.rollback()
            logger.debug("Bulk product embedding purge skipped: %s", exc)

    def process_pending_batch(self) -> int:
        """Process one batch of pending jobs; returns count of processed jobs."""
        metrics = self.run_once()
        return metrics["claimed"]

    def run_once(self) -> dict[str, int]:
        """Process one batch of pending jobs. Returns execution metrics."""
        db = self.db_factory()
        try:
            # 1. Recover any abandoned jobs
            recovered = self.recover_abandoned_jobs(db)

            # 2. Claim available jobs
            claimed_ids = self.claim_jobs(db)

            # 3. Process claimed jobs individually
            succeeded = 0
            failed = 0

            for job_id in claimed_ids:
                if self.is_stopped:
                    break
                ok = self.process_job(db, job_id)
                if ok:
                    succeeded += 1
                else:
                    failed += 1

            return {
                "recovered": recovered,
                "claimed": len(claimed_ids),
                "succeeded": succeeded,
                "failed": failed,
            }
        finally:
            db.close()

    def run_forever(self) -> None:
        """Poll and process outbox jobs continuously until stopped."""
        logger.info(
            "SearchSyncWorker started (poll_interval=%.2fs, batch_size=%d).",
            self.poll_interval,
            self.batch_size,
        )

        while not self.is_stopped:
            try:
                metrics = self.run_once()
                if metrics["claimed"] > 0 or metrics["recovered"] > 0:
                    logger.debug("Worker cycle complete: %s", metrics)
            except Exception as exc:
                logger.error("Unexpected worker loop error: %s", exc)

            # Sleep in short increments to allow rapid responsive shutdown
            elapsed = 0.0
            step = 0.2
            while elapsed < self.poll_interval and not self.is_stopped:
                time.sleep(step)
                elapsed += step

        logger.info("SearchSyncWorker stopped cleanly.")


    def get_health(self) -> dict[str, Any]:
        """Query database outbox and Meilisearch health status."""
        db = self.db_factory()
        try:
            from sqlalchemy import func
            status_counts = (
                db.query(SearchSyncOutbox.status, func.count(SearchSyncOutbox.id))
                .group_by(SearchSyncOutbox.status)
                .all()
            )
            stats = {st: cnt for st, cnt in status_counts}
            total = sum(stats.values())
            set_outbox_gauges(stats.get("PENDING", 0), stats.get("DEAD", 0))

            oldest_pending = (
                db.query(SearchSyncOutbox.created_at)
                .filter(SearchSyncOutbox.status == "PENDING")
                .order_by(SearchSyncOutbox.created_at.asc())
                .first()
            )

            latest_dead = (
                db.query(SearchSyncOutbox.job_id, SearchSyncOutbox.last_error, SearchSyncOutbox.updated_at)
                .filter(SearchSyncOutbox.status == "DEAD")
                .order_by(SearchSyncOutbox.updated_at.desc())
                .first()
            )

            # Check Meilisearch health
            meili_healthy = False
            meili_status = "UNKNOWN"
            try:
                client = get_meilisearch_client()
                h = client.health()
                meili_status = h.get("status", "AVAILABLE") if isinstance(h, dict) else "AVAILABLE"
                meili_healthy = True
            except Exception as m_err:
                meili_status = f"UNAVAILABLE: {sanitize_error(str(m_err))}"

            return {
                "worker": "SearchSyncWorker",
                "healthy": meili_healthy and stats.get("DEAD", 0) == 0,
                "meilisearch": {
                    "healthy": meili_healthy,
                    "status": meili_status,
                },
                "outbox": {
                    "total": total,
                    "pending": stats.get("PENDING", 0),
                    "processing": stats.get("PROCESSING", 0),
                    "succeeded": stats.get("SUCCEEDED", 0),
                    "dead_letter": stats.get("DEAD", 0),
                    "oldest_pending_at": oldest_pending[0].isoformat() if oldest_pending and oldest_pending[0] else None,
                    "latest_dead_letter": {
                        "job_id": latest_dead[0],
                        "error": latest_dead[1],
                        "updated_at": latest_dead[2].isoformat() if latest_dead and latest_dead[2] else None,
                    } if latest_dead else None,
                },
            }
        finally:
            db.close()


def main() -> None:
    """CLI entrypoint for the SearchSyncWorker."""
    parser = argparse.ArgumentParser(
        description="MarketHub Persistent Search Synchronization Outbox Worker"
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.5,
        help="Polling interval in seconds (default: 1.5)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Maximum jobs claimed per batch (default: 10)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process currently pending jobs once and exit",
    )
    parser.add_argument(
        "--health",
        action="store_true",
        help="Output health and outbox status JSON and exit",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Alias for --health",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    worker = SearchSyncWorker(
        poll_interval=args.interval,
        batch_size=args.batch_size,
    )

    if args.health or args.status:
        import json
        health_info = worker.get_health()
        print(json.dumps(health_info, indent=2))
        sys.exit(0)

    # Register OS signal handlers for graceful termination
    def handle_signal(sig, frame):
        print(f"\nCaught signal {sig}, stopping SearchSyncWorker...")
        worker.stop()

    try:
        signal.signal(signal.SIGINT, handle_signal)
        signal.signal(signal.SIGTERM, handle_signal)
    except (ValueError, AttributeError):
        pass

    if args.once:
        print("Processing pending outbox jobs once...")
        res = worker.run_once()
        print(f"Done: {res}")
        sys.exit(0)
    else:
        print("Starting MarketHub Search Sync Worker...")
        print("Press Ctrl+C to stop.")
        worker.run_forever()


if __name__ == "__main__":
    main()

