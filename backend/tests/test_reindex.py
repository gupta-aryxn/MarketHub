"""MarketHub - Bulk Meilisearch Indexing Test Suite (Stage 5)
==========================================================
Verifies:
1. Reindexing chunks eligible products across configurable batch sizes.
2. Indexing is fully idempotent (multiple runs maintain exact document count without duplicates).
3. Database sessions are safely acquired and closed via try/finally.
4. Edge cases like zero eligible products are cleanly handled.
5. Partial failures in individual batches are caught, logged, and isolated.
6. Search verification confirms real products are queryable in Meilisearch.
"""

from __future__ import annotations

import math
import os
import sys
from unittest.mock import MagicMock, patch

import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.db.session import SessionLocal  # noqa: E402
from app.search.meilisearch_client import get_meilisearch_client, get_products_index  # noqa: E402
from app.search.product_document import get_eligible_products_query  # noqa: E402
from cli.reindex_meilisearch import reindex_all_products  # noqa: E402


@pytest.fixture(scope="module")
def db_session():
    """Yield a database session for testing verification."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="module")
def meili_index():
    """Return the Meilisearch products index."""
    return get_products_index()


def test_reindex_batching_logic(db_session, meili_index):
    """Verify products are correctly chunked into batches of specified size and all tasks succeed."""
    eligible_count = get_eligible_products_query(db_session).count()
    assert eligible_count > 0, "Database must contain at least 1 eligible product for testing"

    batch_size = 400
    expected_batches = math.ceil(eligible_count / batch_size)

    report = reindex_all_products(batch_size=batch_size, wait=True, timeout_ms=15000, db=db_session)

    assert report["status"] == "success"
    assert report["total_eligible"] == eligible_count
    assert report["successfully_indexed"] == eligible_count
    assert report["failed_batches_count"] == 0
    assert report["failed_documents_count"] == 0
    assert report["batches_processed"] == expected_batches
    assert len(report["tasks"]) == expected_batches

    for task_info in report["tasks"]:
        assert task_info["status"] == "succeeded"
        assert task_info["task_uid"] is not None
        assert task_info["documents_in_batch"] <= batch_size


def test_reindex_idempotency(db_session, meili_index):
    """Verify running reindex multiple times produces identical state without document duplication."""
    eligible_count = get_eligible_products_query(db_session).count()

    # First reindex run
    report_1 = reindex_all_products(batch_size=500, wait=True, timeout_ms=15000, db=db_session)
    assert report_1["status"] == "success"
    assert report_1["successfully_indexed"] == eligible_count

    # Second reindex run immediately following
    report_2 = reindex_all_products(batch_size=500, wait=True, timeout_ms=15000, db=db_session)
    assert report_2["status"] == "success"
    assert report_2["successfully_indexed"] == eligible_count

    # Verify Meilisearch document count matches eligible count, not 2x
    stats = meili_index.get_stats()
    assert stats.number_of_documents == eligible_count


def test_reindex_session_closure():
    """Verify that when db=None, a session is created and guaranteed to be closed."""
    mock_session = MagicMock()
    mock_session.query.return_value.count.return_value = 0

    with patch("cli.reindex_meilisearch.SessionLocal", return_value=mock_session):
        with patch("cli.reindex_meilisearch.get_eligible_products_query") as mock_query:
            mock_query.return_value.count.return_value = 0
            report = reindex_all_products(batch_size=10, wait=True, db=None)

            assert report["status"] == "success"
            assert report["total_eligible"] == 0
            mock_session.close.assert_called_once()


def test_reindex_session_closure_on_exception():
    """Verify that database session is closed even if Meilisearch index check raises an error."""
    mock_session = MagicMock()

    with patch("cli.reindex_meilisearch.SessionLocal", return_value=mock_session):
        with patch("cli.reindex_meilisearch.get_products_index", side_effect=RuntimeError("Index unreachable")):
            with pytest.raises(RuntimeError, match="is inaccessible"):
                reindex_all_products(batch_size=10, wait=True, db=None)

            mock_session.close.assert_called_once()


def test_reindex_zero_eligible_products(db_session):
    """Verify clean handling when no eligible products exist."""
    mock_query = MagicMock()
    mock_query.count.return_value = 0

    with patch("cli.reindex_meilisearch.get_eligible_products_query", return_value=mock_query):
        report = reindex_all_products(batch_size=500, wait=True, db=db_session)

        assert report["status"] == "success"
        assert report["total_eligible"] == 0
        assert report["successfully_indexed"] == 0
        assert report["batches_processed"] == 0
        assert len(report["tasks"]) == 0
        assert report["failed_batches_count"] == 0


def test_reindex_partial_failure_handling(db_session):
    """Verify that a batch failure is captured, logged, and isolated without aborting other batches."""
    eligible_count = get_eligible_products_query(db_session).count()
    assert eligible_count >= 2

    # Simulate batch 1 failing during wait_for_task, while subsequent batches succeed
    call_count = {"count": 0}
    real_client = get_meilisearch_client()
    real_wait = real_client.wait_for_task

    def simulated_wait_for_task(task_uid, timeout_in_ms=30000):
        call_count["count"] += 1
        if call_count["count"] == 1:
            # Return failed task mock
            failed_task = MagicMock()
            failed_task.status = "failed"
            failed_task.uid = task_uid
            failed_task.duration = "0.01s"
            failed_task.error = {"message": "Simulated disk full error"}
            return failed_task
        return real_wait(task_uid, timeout_in_ms=timeout_in_ms)

    test_batch = min(400, eligible_count)
    with patch.object(real_client, "wait_for_task", side_effect=simulated_wait_for_task):
        report = reindex_all_products(batch_size=test_batch, wait=True, timeout_ms=15000, db=db_session)

        assert report["status"] == "partial_failure"
        assert report["failed_batches_count"] == 1
        assert report["failed_documents_count"] == test_batch
        assert report["successfully_indexed"] == eligible_count - test_batch
        assert len(report["failed_batches"]) == 1
        assert "Simulated disk full" in str(report["failed_batches"][0]["error"])

    # Re-sync to restore clean index state
    clean_report = reindex_all_products(batch_size=500, wait=True, db=db_session)
    assert clean_report["status"] == "success"


def test_search_verification_products(db_session, meili_index):
    """Verify that search finds actual indexed products with real data."""
    # Ensure all eligible products are indexed
    reindex_all_products(batch_size=500, wait=True, db=db_session)

    # Search for "Iphone"
    iphone_res = meili_index.search("Iphone")
    assert len(iphone_res["hits"]) > 0
    hit_names = [h["name"] for h in iphone_res["hits"]]
    assert any("Iphone" in name for name in hit_names)

    # Search for "Scarf"
    scarf_res = meili_index.search("Scarf")
    assert len(scarf_res["hits"]) > 0
    scarf_names = [h["name"] for h in scarf_res["hits"]]
    assert any("Scarf" in name for name in scarf_names)

    # Filterable attribute check
    in_stock_res = meili_index.search("", {"filter": "stock_quantity > 0"})
    assert len(in_stock_res["hits"]) > 0
    for hit in in_stock_res["hits"]:
        assert hit["stock_quantity"] > 0

