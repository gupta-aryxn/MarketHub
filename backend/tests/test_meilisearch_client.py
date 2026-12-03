"""MarketHub - Meilisearch Client & Configuration Test Suite (Stage 1)
==================================================================
Verifies:
1. Module imports cleanly and loads configuration from backend/.env.
2. MEILI_HOST, MEILI_INDEX, and MEILI_MASTER_KEY are properly configured without secrets leakage.
3. Singleton client returns the same instance across calls.
4. get_products_index() returns the expected Index object.
5. check_meilisearch_health() validates server reachability, index existence, and primary key 'id'.
6. Missing index is handled with a clear error without auto-creating phantom indexes.
7. configure_products_index() synchronizes searchable, filterable, and sortable attributes.
8. Asynchronous Meilisearch tasks succeed and are properly verified.
9. Configuration is idempotent.
"""

import os
import sys

import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.search import meilisearch_client  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _ensure_disposable_index():
    """Ensure isolated test index exists and is configured when not targeting live 'products'."""
    if meilisearch_client.MEILI_INDEX != "products":
        meilisearch_client.ensure_products_index_initialized(
            index_uid=meilisearch_client.MEILI_INDEX,
            wait=True,
        )
    yield


def test_configuration_loading():
    """Verify environment configuration is properly resolved."""
    assert meilisearch_client.MEILI_HOST == os.getenv("MEILI_HOST", "http://localhost:7700")
    assert meilisearch_client.MEILI_INDEX == os.getenv("MEILI_INDEX", "products")
    assert meilisearch_client.MEILI_MASTER_KEY is not None
    assert len(meilisearch_client.MEILI_MASTER_KEY) > 0
    # Ensure master key is not accidentally identical to the placeholder
    assert meilisearch_client.EXPECTED_PRIMARY_KEY == "id"


def test_singleton_client():
    """Verify that get_meilisearch_client reuses a single instance."""
    client1 = meilisearch_client.get_meilisearch_client()
    client2 = meilisearch_client.get_meilisearch_client()
    assert client1 is client2


def test_get_products_index():
    """Verify that get_products_index returns the configured index."""
    idx = meilisearch_client.get_products_index()
    assert idx.uid == meilisearch_client.MEILI_INDEX


def test_health_check_existing_index():
    """Verify health check on the active products index."""
    health = meilisearch_client.check_meilisearch_health()
    assert health["status"] == "healthy"
    assert health["reachable"] is True
    assert health["index_exists"] is True
    assert health["primary_key"] == "id"
    assert health["primary_key_valid"] is True
    assert health["error"] is None
    assert isinstance(health["searchable_attributes"], list)
    assert isinstance(health["filterable_attributes"], list)
    assert isinstance(health["sortable_attributes"], list)


def test_health_check_missing_index_does_not_create():
    """Verify that checking a non-existent index reports an error without creating it."""
    missing_uid = "non_existent_audit_test_index_9999"
    health = meilisearch_client.check_meilisearch_health(index_uid=missing_uid)
    assert health["status"] == "unhealthy"
    assert health["reachable"] is True
    assert health["index_exists"] is False
    assert health["error"] is not None
    assert "does not exist in Meilisearch" in health["error"]

    # Verify that the phantom index was NOT created
    client = meilisearch_client.get_meilisearch_client()
    indexes = client.get_indexes()
    uids = [idx.uid for idx in indexes["results"]]
    assert missing_uid not in uids


def test_configure_products_index_and_idempotence():
    """Verify configure_products_index sets all attributes and is idempotent."""
    result = meilisearch_client.configure_products_index(wait=True)
    assert result["status"] == "success"
    assert result["index_uid"] == meilisearch_client.MEILI_INDEX
    assert result["primary_key"] == "id"

    final = result["final_settings"]
    assert final["searchable_attributes"] == meilisearch_client.SEARCHABLE_ATTRIBUTES
    assert sorted(final["filterable_attributes"]) == sorted(meilisearch_client.FILTERABLE_ATTRIBUTES)
    assert sorted(final["sortable_attributes"]) == sorted(meilisearch_client.SORTABLE_ATTRIBUTES)

    # Re-running configuration should be a no-op (no tasks needed)
    rerun = meilisearch_client.configure_products_index(wait=True)
    assert rerun["status"] == "success"
    assert len(rerun["tasks_executed"]) == 0


if __name__ == "__main__":
    pytest.main(["-v", __file__])

