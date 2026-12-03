"""MarketHub Initial & Bulk Meilisearch Indexing Utility (Stage 5).

Imports eligible PostgreSQL product records into the existing Meilisearch 'products' index.

Guarantees:
- Strictly enforces MarketHub product eligibility rules via product_document.py.
- Configurable chunked batching (default 500 per batch) to prevent memory spikes.
- Asynchronous indexing task verification via client.wait_for_task().
- Fully idempotent: upserts documents by primary key 'id' without creating duplicates.
- Operates strictly on the existing index without creating secondary indexes or deleting/truncating.
- Safe resource management: database sessions are reliably closed via try/finally.
- Comprehensive metrics: tracks total DB products, eligible, skipped, indexed, failed batches, and task UIDs.
- Zero credential exposure in logs or CLI output.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from typing import Any

# Ensure backend directory is in sys.path when executed directly
_CURRENT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _CURRENT_DIR not in sys.path:
    sys.path.insert(0, _CURRENT_DIR)

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import Product
from app.search.product_document import build_product_documents, get_eligible_products_query
from app.search.meilisearch_client import (
    get_meilisearch_client,
    get_products_index,
    ensure_products_index_initialized,
    EXPECTED_PRIMARY_KEY,
    MEILI_INDEX,
)

logger = logging.getLogger("markethub.reindex")


def reindex_all_products(
    batch_size: int = 500,
    wait: bool = True,
    timeout_ms: int = 30000,
    db: Session | None = None,
) -> dict[str, Any]:
    """Import all eligible PostgreSQL product records into the Meilisearch products index.

    Args:
        batch_size: Maximum number of product documents to fetch and send per batch. Default: 500.
        wait: Whether to wait for each Meilisearch task to finish before proceeding to the next batch.
        timeout_ms: Maximum wait duration per task in milliseconds. Default: 30000 (30 seconds).
        db: Optional active SQLAlchemy session. If None, a session is created and safely closed.

    Returns:
        dict: Detailed execution report including counts, tasks, durations, and search verification.
    """
    start_time = time.perf_counter()
    own_session = db is None
    session = db if db is not None else SessionLocal()

    tasks_log: list[dict[str, Any]] = []
    failed_batches: list[dict[str, Any]] = []
    successfully_indexed = 0
    failed_documents = 0
    batch_index = 0

    try:
        # 1. Connect to Meilisearch and ensure index exists & configured
        try:
            ensure_products_index_initialized(wait=True, timeout_ms=timeout_ms)
            client = get_meilisearch_client()
            index = get_products_index()
            fetched_index = client.get_index(MEILI_INDEX)
            if fetched_index.primary_key != EXPECTED_PRIMARY_KEY:
                raise RuntimeError(
                    f"Index '{MEILI_INDEX}' primary key is '{fetched_index.primary_key}', "
                    f"expected '{EXPECTED_PRIMARY_KEY}'."
                )
        except Exception as exc:
            logger.error("Failed to access existing Meilisearch index '%s': %s", MEILI_INDEX, exc)
            raise RuntimeError(f"Meilisearch index '{MEILI_INDEX}' is inaccessible: {exc}") from exc

        # 2. Count PostgreSQL products
        total_db_products = session.query(Product).count()
        eligible_query = get_eligible_products_query(session)
        total_eligible = eligible_query.count()
        skipped_products = max(0, total_db_products - total_eligible)

        logger.info(
            "Found %d total products in PostgreSQL: %d eligible, %d skipped (ineligible).",
            total_db_products,
            total_eligible,
            skipped_products,
        )

        # 3. If no eligible products, return immediately
        if total_eligible == 0:
            logger.info("No eligible products found for indexing.")
            elapsed = round(time.perf_counter() - start_time, 3)
            final_doc_count = 0
            try:
                final_doc_count = index.get_stats().number_of_documents
            except Exception:
                pass
            return {
                "status": "success",
                "total_db_products": total_db_products,
                "total_eligible": 0,
                "successfully_indexed": 0,
                "skipped_products": skipped_products,
                "failed_batches_count": 0,
                "failed_documents_count": 0,
                "batches_processed": 0,
                "tasks": [],
                "failed_batches": [],
                "final_index_document_count": final_doc_count,
                "execution_time_seconds": elapsed,
                "search_verification": None,
            }

        # 4. Process eligible products in batches
        safe_batch_size = max(1, int(batch_size))
        offset = 0

        while offset < total_eligible:
            batch_index += 1
            batch_docs = build_product_documents(
                db=session,
                limit=safe_batch_size,
                offset=offset,
            )

            if not batch_docs:
                break

            doc_count = len(batch_docs)
            logger.info(
                "Batch %d: Processing %d products (offset %d to %d)...",
                batch_index,
                doc_count,
                offset,
                offset + doc_count,
            )

            task_record: dict[str, Any] = {
                "batch": batch_index,
                "task_uid": None,
                "documents_in_batch": doc_count,
                "status": "pending",
                "error": None,
            }

            try:
                task_info = index.add_documents(batch_docs, primary_key=EXPECTED_PRIMARY_KEY)
                task_uid = getattr(task_info, "task_uid", None) or getattr(task_info, "uid", None)
                task_record["task_uid"] = task_uid

                if wait and task_uid is not None:
                    task = client.wait_for_task(task_uid, timeout_in_ms=timeout_ms)
                    task_status = getattr(task, "status", "unknown")
                    task_record["status"] = task_status
                    task_record["duration"] = getattr(task, "duration", None)

                    if task_status == "succeeded":
                        successfully_indexed += doc_count
                        logger.info(
                            "Batch %d: Task #%s succeeded (%d documents indexed).",
                            batch_index,
                            task_uid,
                            doc_count,
                        )
                    else:
                        task_error = getattr(task, "error", None)
                        task_record["error"] = str(task_error)
                        failed_batches.append(task_record)
                        failed_documents += doc_count
                        logger.error(
                            "Batch %d: Task #%s failed with status '%s': %s",
                            batch_index,
                            task_uid,
                            task_status,
                            task_error,
                        )
                else:
                    # Enqueued asynchronously without waiting
                    task_record["status"] = "enqueued"
                    successfully_indexed += doc_count
                    logger.info("Batch %d: Task #%s enqueued.", batch_index, task_uid)

                tasks_log.append(task_record)

            except Exception as batch_exc:
                err_msg = str(batch_exc)
                logger.error("Batch %d indexing failed with exception: %s", batch_index, err_msg)
                task_record["status"] = "failed"
                task_record["error"] = err_msg
                failed_batches.append(task_record)
                failed_documents += doc_count
                tasks_log.append(task_record)

            offset += safe_batch_size

        # 5. Fetch final index stats
        final_doc_count = None
        try:
            stats = index.get_stats()
            final_doc_count = stats.number_of_documents
        except Exception as stats_exc:
            logger.warning("Could not fetch final index document count: %s", stats_exc)

        # 6. Perform live search verification
        search_verification: dict[str, Any] | None = None
        if successfully_indexed > 0:
            try:
                # Query index with empty search to get sample indexed hits
                sample_res = index.search("", {"limit": 5})
                sample_hits = sample_res.get("hits", [])
                search_verification = {
                    "verified": len(sample_hits) > 0,
                    "sample_hits_count": len(sample_hits),
                    "estimated_total_hits": sample_res.get(
                        "estimatedTotalHits", sample_res.get("totalHits", len(sample_hits))
                    ),
                    "sample_products": [
                        {
                            "id": hit.get("id"),
                            "name": hit.get("name"),
                            "price": hit.get("price"),
                            "seller_name": hit.get("seller_name"),
                            "in_stock": hit.get("is_in_stock"),
                        }
                        for hit in sample_hits[:3]
                    ],
                }
            except Exception as search_exc:
                logger.warning("Search verification failed: %s", search_exc)
                search_verification = {
                    "verified": False,
                    "error": str(search_exc),
                }

        elapsed_seconds = round(time.perf_counter() - start_time, 3)

        if len(failed_batches) == 0:
            status_str = "success"
        elif successfully_indexed > 0:
            status_str = "partial_failure"
        else:
            status_str = "failed"

        return {
            "status": status_str,
            "total_db_products": total_db_products,
            "total_eligible": total_eligible,
            "successfully_indexed": successfully_indexed,
            "skipped_products": skipped_products,
            "failed_batches_count": len(failed_batches),
            "failed_documents_count": failed_documents,
            "batches_processed": batch_index,
            "tasks": tasks_log,
            "failed_batches": failed_batches,
            "final_index_document_count": final_doc_count,
            "execution_time_seconds": elapsed_seconds,
            "search_verification": search_verification,
        }

    finally:
        if own_session:
            session.close()


def main() -> None:
    """CLI entrypoint for MarketHub product reindexing."""
    parser = argparse.ArgumentParser(
        description="MarketHub Bulk Meilisearch Indexing Utility (Stage 5)"
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Batch size for fetching and sending products (default: 500)",
    )
    parser.add_argument(
        "--timeout-ms",
        type=int,
        default=30000,
        help="Task wait timeout in milliseconds (default: 30000)",
    )
    parser.add_argument(
        "--no-wait",
        action="store_true",
        help="Enqueue indexing tasks without waiting for completion",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    print("=" * 65)
    print("MarketHub Initial & Bulk Meilisearch Indexing (Stage 5)")
    print("=" * 65)
    print(f"Target Index: {MEILI_INDEX}")
    print(f"Batch Size:   {args.batch_size}")
    print(f"Task Wait:    {'No' if args.no_wait else f'Yes (timeout: {args.timeout_ms} ms)'}")
    print("-" * 65)

    try:
        report = reindex_all_products(
            batch_size=args.batch_size,
            wait=not args.no_wait,
            timeout_ms=args.timeout_ms,
        )

        print("\n" + "=" * 65)
        print("REINDEX EXECUTION SUMMARY")
        print("=" * 65)
        print(f"Status:                      {report['status'].upper()}")
        print(f"Total PostgreSQL Products:   {report['total_db_products']}")
        print(f"Total Eligible Products:     {report['total_eligible']}")
        print(f"Skipped Ineligible Products: {report['skipped_products']}")
        print(f"Successfully Indexed:        {report['successfully_indexed']}")
        print(f"Batches Processed:           {report['batches_processed']}")
        print(f"Failed Batches:              {report['failed_batches_count']}")
        print(f"Failed Documents:            {report['failed_documents_count']}")
        print(f"Final Index Document Count:  {report['final_index_document_count']}")
        print(f"Execution Time:              {report['execution_time_seconds']}s")

        print("\nTask UIDs and Statuses:")
        for t in report["tasks"]:
            dur_str = f" ({t.get('duration')})" if t.get("duration") else ""
            err_str = f" - Error: {t.get('error')}" if t.get("error") else ""
            print(f"  • Batch {t['batch']}: Task UID #{t['task_uid']} -> {t['status']}{dur_str}{err_str}")

        if report.get("search_verification"):
            sv = report["search_verification"]
            print("\nLive Search Verification:")
            print(f"  • Verified: {sv.get('verified')}")
            print(f"  • Estimated Total Hits: {sv.get('estimated_total_hits')}")
            for p in sv.get("sample_products", []):
                print(f"    - [{p.get('id')}] {p.get('name')} | ₹{p.get('price')} | Seller: {p.get('seller_name')} | In Stock: {p.get('in_stock')}")

        print("=" * 65)

        if report["status"] == "failed":
            sys.exit(1)

    except Exception as exc:
        print(f"\nFATAL: Reindex aborted with error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
