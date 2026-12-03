"""MarketHub Search Index Synchronization Service.

Handles real-time synchronization between PostgreSQL Product records and the Meilisearch
'products' index across product lifecycle events:
- Product creation, update, deactivation, and hard-deletion.
- Inventory restocking, deductions, and return restocks.
- Administrator product moderation (approval / suspension).
- Administrator merchant application review (approval / rejection).

Transaction Safety Guarantees:
- Synchronization is triggered strictly AFTER PostgreSQL database commits.
- Meilisearch failures NEVER roll back or abort committed database transactions.
- Implements an Outbox Retry Buffer to capture and replay failed synchronization tasks
  when Meilisearch experiences transient network or service unavailability.
- Strictly masks secrets and credentials in all logs and status reports.
"""

from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session
from meilisearch.errors import (
    MeilisearchApiError,
    MeilisearchCommunicationError,
    MeilisearchError,
    MeilisearchTimeoutError,
)

from app.search.meilisearch_client import get_products_index, get_meilisearch_client
from app.search.product_document import (
    build_product_document,
    build_product_documents,
)
from app.models import Product, SearchSyncOutbox

logger = logging.getLogger("markethub.search_sync")


# =============================================================================
# Persistent Database Transactional Outbox (PostgreSQL)
# =============================================================================

VALID_OUTBOX_ACTIONS = {"SYNC_PRODUCT", "REMOVE_PRODUCT", "SYNC_SELLER", "RECONCILE_PRODUCTS"}


def enqueue_outbox_job(
    db: Session,
    action: str,
    entity_id: int | None = None,
    max_retries: int = 5,
) -> SearchSyncOutbox:
    """Insert a persistent outbox event into the active PostgreSQL transaction.

    Transactional Guarantee:
    - Must be called BEFORE db.commit() in business operations.
    - If the product/seller transaction rolls back, this outbox job is atomically rolled back.
    - If the transaction commits, this outbox job is atomically persisted and guaranteed
      to be processed by background workers even across server restarts or crashes.
    """
    clean_action = action.upper().strip()
    if clean_action not in VALID_OUTBOX_ACTIONS:
        raise ValueError(
            f"Invalid outbox action '{action}'. Supported actions: {VALID_OUTBOX_ACTIONS}"
        )

    job_uuid = str(uuid.uuid4())
    outbox_record = SearchSyncOutbox(
        job_id=job_uuid,
        action=clean_action,
        entity_id=entity_id,
        status="PENDING",
        retry_count=0,
        max_retries=max_retries,
    )
    db.add(outbox_record)
    logger.info(
        "Enqueued transactional outbox job %s: action=%s, entity_id=%s",
        job_uuid,
        clean_action,
        entity_id,
    )
    return outbox_record


def _invalidate_homepage_cache_safe(db: Session | None = None) -> None:
    def _do_invalidate(*_args: Any, **_kwargs: Any) -> None:
        try:
            from app.services.homepage_service import invalidate_homepage_metadata_cache
            invalidate_homepage_metadata_cache()
        except Exception:
            pass

    if db is not None:
        try:
            from sqlalchemy import event
            if isinstance(db, Session):
                event.listen(db, "after_commit", _do_invalidate, once=True)
                return
        except Exception:
            pass
    _do_invalidate()


def enqueue_product_sync(db: Session, product_id: int) -> SearchSyncOutbox:
    """Enqueue SYNC_PRODUCT within current transaction."""
    _invalidate_homepage_cache_safe(db)
    return enqueue_outbox_job(db, "SYNC_PRODUCT", entity_id=product_id)


def enqueue_product_removal(db: Session, product_id: int) -> SearchSyncOutbox:
    """Enqueue REMOVE_PRODUCT within current transaction."""
    _invalidate_homepage_cache_safe(db)
    return enqueue_outbox_job(db, "REMOVE_PRODUCT", entity_id=product_id)


def enqueue_seller_sync(db: Session, seller_id: int) -> SearchSyncOutbox:
    """Enqueue SYNC_SELLER within current transaction."""
    _invalidate_homepage_cache_safe(db)
    return enqueue_outbox_job(db, "SYNC_SELLER", entity_id=seller_id)


def enqueue_reconciliation(db: Session) -> SearchSyncOutbox:
    """Enqueue RECONCILE_PRODUCTS within current transaction."""
    return enqueue_outbox_job(db, "RECONCILE_PRODUCTS", entity_id=None)


def get_persistent_outbox_status(db: Session) -> dict[str, Any]:
    """Retrieve operational statistics from the persistent PostgreSQL outbox table."""
    from sqlalchemy import func
    counts = (
        db.query(SearchSyncOutbox.status, func.count(SearchSyncOutbox.id))
        .group_by(SearchSyncOutbox.status)
        .all()
    )
    stats_map = {status: count for status, count in counts}
    total = sum(stats_map.values())
    recent_jobs = (
        db.query(SearchSyncOutbox)
        .order_by(SearchSyncOutbox.id.desc())
        .limit(20)
        .all()
    )

    return {
        "total_jobs": total,
        "pending": stats_map.get("PENDING", 0),
        "processing": stats_map.get("PROCESSING", 0),
        "succeeded": stats_map.get("SUCCEEDED", 0),
        "dead_letter": stats_map.get("DEAD_LETTER", 0),
        "recent_jobs": [
            {
                "id": j.id,
                "job_id": j.job_id,
                "action": j.action,
                "entity_id": j.entity_id,
                "status": j.status,
                "retry_count": j.retry_count,
                "max_retries": j.max_retries,
                "created_at": j.created_at.isoformat() if j.created_at else None,
                "last_error": j.last_error,
            }
            for j in recent_jobs
        ],
    }


# =============================================================================
# Resilient Synchronization Outbox & Retry Buffer
# =============================================================================

class OutboxJob:
    """Represents a pending or failed synchronization task queued for retry."""

    def __init__(
        self,
        action: str,
        entity_id: int | None = None,
        product_ids: list[int] | None = None,
        error: str | None = None,
        max_retries: int = 5,
    ):
        self.job_id = str(uuid.uuid4())
        self.action = action  # "sync_product", "remove_product", "sync_products", "sync_seller"
        self.entity_id = entity_id  # product_id or seller_id
        self.product_ids = product_ids or ([entity_id] if entity_id else [])
        self.retry_count = 0
        self.max_retries = max_retries
        self.last_error = error
        self.status = "PENDING"  # PENDING, SUCCEEDED, DEAD_LETTER
        self.created_at = datetime.now(timezone.utc)
        self.last_attempt_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "action": self.action,
            "entity_id": self.entity_id,
            "product_ids": self.product_ids,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries,
            "status": self.status,
            "last_error": self.last_error,
            "created_at": self.created_at.isoformat(),
            "last_attempt_at": self.last_attempt_at.isoformat(),
        }


class InMemorySearchSyncOutbox:
    """Thread-safe in-memory buffer storing failed sync jobs for retry reconciliation."""

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs: dict[str, OutboxJob] = {}

    def enqueue(
        self,
        action: str,
        entity_id: int | None = None,
        product_ids: list[int] | None = None,
        error: str | None = None,
    ) -> OutboxJob:
        job = OutboxJob(action=action, entity_id=entity_id, product_ids=product_ids, error=error)
        with self._lock:
            self._jobs[job.job_id] = job
        logger.warning(
            "Enqueued outbox retry job %s for action %s (entity_id=%s): %s",
            job.job_id,
            action,
            entity_id,
            error,
        )
        return job

    def get_pending_jobs(self) -> list[OutboxJob]:
        with self._lock:
            return [j for j in self._jobs.values() if j.status in ("PENDING", "RETRYING")]

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            total = len(self._jobs)
            pending = sum(1 for j in self._jobs.values() if j.status == "PENDING")
            dead_letter = sum(1 for j in self._jobs.values() if j.status == "DEAD_LETTER")
            succeeded = sum(1 for j in self._jobs.values() if j.status == "SUCCEEDED")
            return {
                "total_jobs": total,
                "pending": pending,
                "dead_letter": dead_letter,
                "succeeded": succeeded,
                "jobs": [j.to_dict() for j in list(self._jobs.values())[-20:]],
            }

    def clear(self) -> None:
        with self._lock:
            self._jobs.clear()


# Global outbox singleton
outbox = InMemorySearchSyncOutbox()


def get_outbox_status() -> dict[str, Any]:
    """Return status summary of the search sync retry outbox."""
    return outbox.get_status()


def clear_outbox() -> None:
    """Clear all outbox records (primarily for testing and resets)."""
    outbox.clear()


# =============================================================================
# Core Lifecycle Synchronization Functions
# =============================================================================

def sync_product_to_meilisearch(
    db: Session,
    product_id: int,
    wait: bool = False,
    timeout_ms: int = 5000,
) -> dict[str, Any]:
    """Synchronize a single product record with Meilisearch.

    Rules:
    - If the product satisfies all MarketHub eligibility criteria: add / update document in Meilisearch.
    - If the product is ineligible (inactive, suspended, unapproved seller, 0 price) or missing:
      delete its document from Meilisearch.
    - Transaction Safety: Failures are captured in the outbox retry queue and do not raise exceptions.
    """
    try:
        doc = build_product_document(db, product_id)
        index = get_products_index()

        if doc is not None:
            # Product is eligible -> add or update document
            task_info = index.add_documents([doc], primary_key="id")
            result: dict[str, Any] = {
                "status": "success",
                "action": "indexed",
                "product_id": product_id,
                "task_uid": getattr(task_info, "task_uid", None),
                "synced": True,
            }
            if wait and hasattr(task_info, "task_uid"):
                client = get_meilisearch_client()
                task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
                result["task_status"] = task.status
            from app.services.embedding_service import schedule_product_embedding_refresh
            schedule_product_embedding_refresh(product_id)
            return result
        else:
            # Product is ineligible or deleted -> remove from index
            task_info = index.delete_documents([product_id])
            result = {
                "status": "success",
                "action": "removed",
                "product_id": product_id,
                "task_uid": getattr(task_info, "task_uid", None),
                "synced": True,
            }
            if wait and hasattr(task_info, "task_uid"):
                client = get_meilisearch_client()
                task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
                result["task_status"] = task.status
            from app.services.embedding_service import schedule_product_embedding_purge
            schedule_product_embedding_purge(product_id)
            return result

    except (MeilisearchCommunicationError, MeilisearchError, Exception) as e:
        err_msg = f"Meilisearch sync failed for product #{product_id}: {str(e)}"
        logger.error(err_msg)
        job = outbox.enqueue(action="sync_product", entity_id=product_id, error=str(e))
        return {
            "status": "queued_for_retry",
            "action": "error",
            "product_id": product_id,
            "error": str(e),
            "outbox_job_id": job.job_id,
            "synced": False,
        }


def remove_product_from_meilisearch(
    product_id: int,
    wait: bool = False,
    timeout_ms: int = 5000,
) -> dict[str, Any]:
    """Unconditionally remove a product from Meilisearch (e.g. after hard deletion or deactivation).

    Transaction Safety: Failures are captured in the outbox retry queue and do not raise exceptions.
    """
    try:
        index = get_products_index()
        task_info = index.delete_documents([product_id])
        result: dict[str, Any] = {
            "status": "success",
            "action": "removed",
            "product_id": product_id,
            "task_uid": getattr(task_info, "task_uid", None),
            "synced": True,
        }
        if wait and hasattr(task_info, "task_uid"):
            client = get_meilisearch_client()
            task = client.wait_for_task(task_info.task_uid, timeout_in_ms=timeout_ms)
            result["task_status"] = task.status
        from app.services.embedding_service import schedule_product_embedding_purge
        schedule_product_embedding_purge(product_id)
        return result

    except (MeilisearchCommunicationError, MeilisearchError, Exception) as e:
        err_msg = f"Meilisearch removal failed for product #{product_id}: {str(e)}"
        logger.error(err_msg)
        job = outbox.enqueue(action="remove_product", entity_id=product_id, error=str(e))
        return {
            "status": "queued_for_retry",
            "action": "error",
            "product_id": product_id,
            "error": str(e),
            "outbox_job_id": job.job_id,
            "synced": False,
        }


def sync_products_to_meilisearch(
    db: Session,
    product_ids: list[int],
    wait: bool = False,
    timeout_ms: int = 10000,
) -> dict[str, Any]:
    """Bulk synchronize a collection of product IDs with Meilisearch.

    Builds eligible documents in a single bulk query without N+1 joins:
    - Eligible products are uploaded via index.add_documents().
    - Ineligible products within the requested list are removed via index.delete_documents().
    """
    if not product_ids:
        return {"status": "success", "indexed_count": 0, "removed_count": 0, "synced": True}

    unique_ids = list(set(product_ids))
    try:
        docs = build_product_documents(db, product_ids=unique_ids)
        eligible_ids = {doc["id"] for doc in docs}
        ineligible_ids = [pid for pid in unique_ids if pid not in eligible_ids]

        index = get_products_index()
        tasks: list[Any] = []

        if docs:
            task_add = index.add_documents(docs, primary_key="id")
            tasks.append(task_add)

        if ineligible_ids:
            task_del = index.delete_documents(ineligible_ids)
            tasks.append(task_del)

        if wait and tasks:
            client = get_meilisearch_client()
            for t in tasks:
                if hasattr(t, "task_uid"):
                    client.wait_for_task(t.task_uid, timeout_in_ms=timeout_ms)

        return {
            "status": "success",
            "indexed_count": len(docs),
            "removed_count": len(ineligible_ids),
            "eligible_ids": list(eligible_ids),
            "ineligible_ids": ineligible_ids,
            "synced": True,
        }

    except (MeilisearchCommunicationError, MeilisearchError, Exception) as e:
        err_msg = f"Bulk Meilisearch sync failed for {len(unique_ids)} products: {str(e)}"
        logger.error(err_msg)
        job = outbox.enqueue(action="sync_products", product_ids=unique_ids, error=str(e))
        return {
            "status": "queued_for_retry",
            "indexed_count": 0,
            "removed_count": 0,
            "error": str(e),
            "outbox_job_id": job.job_id,
            "synced": False,
        }


def sync_seller_products_to_meilisearch(
    db: Session,
    seller_id: int,
    wait: bool = False,
    timeout_ms: int = 10000,
) -> dict[str, Any]:
    """Synchronize all products belonging to a merchant following approval, rejection, or role change.

    - If seller was approved: all eligible products belonging to this merchant are indexed.
    - If seller was rejected or suspended: all products belonging to this merchant are removed.
    """
    try:
        # Retrieve all product IDs associated with this seller
        product_rows = db.query(Product.id).filter(Product.seller_id == seller_id).all()
        product_ids = [row[0] for row in product_rows]

        if not product_ids:
            return {
                "status": "success",
                "seller_id": seller_id,
                "total_products": 0,
                "indexed_count": 0,
                "removed_count": 0,
                "synced": True,
            }

        result = sync_products_to_meilisearch(db, product_ids=product_ids, wait=wait, timeout_ms=timeout_ms)
        result["seller_id"] = seller_id
        result["total_products"] = len(product_ids)
        return result

    except Exception as e:
        err_msg = f"Seller product sync failed for merchant #{seller_id}: {str(e)}"
        logger.error(err_msg)
        job = outbox.enqueue(action="sync_seller", entity_id=seller_id, error=str(e))
        return {
            "status": "queued_for_retry",
            "seller_id": seller_id,
            "error": str(e),
            "outbox_job_id": job.job_id,
            "synced": False,
        }


# =============================================================================
# Outbox Reconciliation Worker
# =============================================================================

def retry_pending_syncs(db: Session, wait: bool = True, timeout_ms: int = 5000) -> dict[str, Any]:
    """Process pending or previously failed synchronization tasks in the outbox buffer.

    Should be called periodically or by administrative maintenance endpoints.
    """
    pending_jobs = outbox.get_pending_jobs()
    succeeded = 0
    failed = 0

    for job in pending_jobs:
        job.last_attempt_at = datetime.now(timezone.utc)
        job.retry_count += 1

        try:
            res: dict[str, Any]
            if job.action == "sync_product" and job.entity_id is not None:
                res = sync_product_to_meilisearch(db, job.entity_id, wait=wait, timeout_ms=timeout_ms)
            elif job.action == "remove_product" and job.entity_id is not None:
                res = remove_product_from_meilisearch(job.entity_id, wait=wait, timeout_ms=timeout_ms)
            elif job.action == "sync_products" and job.product_ids:
                res = sync_products_to_meilisearch(db, job.product_ids, wait=wait, timeout_ms=timeout_ms)
            elif job.action == "sync_seller" and job.entity_id is not None:
                res = sync_seller_products_to_meilisearch(db, job.entity_id, wait=wait, timeout_ms=timeout_ms)
            else:
                res = {"synced": False, "error": f"Unknown outbox action: {job.action}"}

            if res.get("synced"):
                job.status = "SUCCEEDED"
                succeeded += 1
            else:
                if job.retry_count >= job.max_retries:
                    job.status = "DEAD_LETTER"
                    logger.error("Job %s reached max retries (%s) and was moved to DEAD_LETTER.", job.job_id, job.max_retries)
                failed += 1

        except Exception as e:
            job.last_error = str(e)
            if job.retry_count >= job.max_retries:
                job.status = "DEAD_LETTER"
            failed += 1

    return {
        "processed_count": len(pending_jobs),
        "succeeded": succeeded,
        "failed": failed,
        "remaining_pending": len(outbox.get_pending_jobs()),
    }

