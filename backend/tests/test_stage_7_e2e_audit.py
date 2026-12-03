"""MarketHub - Stage 7: End-to-End Testing & Final Audit Suite
============================================================
Comprehensive audit verifying:
1. Actual Search Flow: keyword, typo tolerance, filters, sorting, pagination, empty results, validation errors.
2. Product Lifecycle Synchronization: create, update (title/price/category/SKU), stock adjustment, deactivation,
   moderation approval/rejection, seller approval/rejection, and deletion.
3. PostgreSQL Fallback: graceful degradation when Meilisearch is unavailable with identical schema and eligibility rules.
4. Index Consistency: document count parity, zero orphaned or stale documents, zero duplicates, field-by-field integrity.
5. Reliability & Outbox: failure isolation, retry behavior, and verification of in-memory queue characteristics.
6. Performance & Latency: empirical benchmarking of Meilisearch queries vs PostgreSQL fallback.
"""

from __future__ import annotations

import os
import sys
import time
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient  # noqa: E402
from meilisearch.errors import MeilisearchApiError, MeilisearchCommunicationError  # noqa: E402

from app.core.auth import hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Category, Product, SellerApplication, User  # noqa: E402
from app.search.meilisearch_client import (  # noqa: E402
    get_meilisearch_client,
    get_products_index,
)
from app.search.product_document import build_product_documents  # noqa: E402
from app.search.search_service import search_products  # noqa: E402
from app.search.search_sync import (  # noqa: E402
    outbox,
    remove_product_from_meilisearch,
    retry_pending_syncs,
    sync_product_to_meilisearch,
    sync_seller_products_to_meilisearch,
)


@pytest.fixture(scope="module")
def db_session():
    """Yield an isolated database session for audit verification."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="module")
def meili_index():
    """Return the active Meilisearch products index."""
    return get_products_index()


@pytest.fixture(scope="module")
def http_client():
    """Return FastAPI TestClient for HTTP endpoint testing."""
    return TestClient(app)


def wait_for_meili_doc(index, doc_id: int, expected_field: str | None = None, expected_val: Any = None, timeout: float = 3.0):
    """Poll Meilisearch until document exists and optionally matches expected field value."""
    start = time.time()
    last_doc = None
    while time.time() - start < timeout:
        try:
            doc = index.get_document(doc_id)
            last_doc = doc
            if expected_field is None:
                return doc
            val = getattr(doc, expected_field, None)
            if val == expected_val:
                return doc
        except MeilisearchApiError:
            pass
        time.sleep(0.05)
    return last_doc


def wait_for_meili_doc_absence(index, doc_id: int, timeout: float = 3.0) -> bool:
    """Poll Meilisearch until document is confirmed deleted."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            index.get_document(doc_id)
            time.sleep(0.05)
        except MeilisearchApiError:
            return True
    return False


# ==============================================================================
# 1. ACTUAL SEARCH FLOW VERIFICATION
# ==============================================================================

def test_actual_search_flow_keywords_and_typos(http_client):
    """Verify live search handles exact keywords and typo-tolerant queries."""
    # 1. Exact keyword search for iPhone
    res_exact = http_client.get("/api/search/products?q=Iphone")
    assert res_exact.status_code == 200
    data_exact = res_exact.json()
    assert data_exact["total"] >= 4
    assert any("iphone" in p["name"].lower() for p in data_exact["products"])

    # 2. Typo-tolerant query: 'iphne' (missing 'o')
    res_typo = http_client.get("/api/search/products?q=iphne")
    assert res_typo.status_code == 200
    data_typo = res_typo.json()
    assert data_typo["total"] >= 4
    assert any("iphone" in p["name"].lower() for p in data_typo["products"])

    # 3. Typo-tolerant query: 'soffa' (1 typo for 'sofa')
    res_sofa = http_client.get("/api/search/products?q=soffa")
    assert res_sofa.status_code == 200
    data_sofa = res_sofa.json()
    assert data_sofa["total"] >= 1
    assert any("sofa" in p["name"].lower() for p in data_sofa["products"])

    # 4. Typo-tolerant query: 'scaff' (missing 'r')
    res_scarf = http_client.get("/api/search/products?q=scaff")
    assert res_scarf.status_code == 200
    data_scarf = res_scarf.json()
    assert data_scarf["total"] >= 2
    assert any("scarf" in p["name"].lower() for p in data_scarf["products"])


def test_actual_search_flow_filters_and_sorting(http_client):
    """Verify category, price, in_stock filtering, and sorting modes."""
    # 1. Category Filter (Category 1 = Electronics)
    res_cat = http_client.get("/api/search/products?category_id=1")
    assert res_cat.status_code == 200
    data_cat = res_cat.json()
    assert data_cat["total"] >= 4
    for p in data_cat["products"]:
        assert p["category_id"] == 1

    # 2. Price Range Filter ($600 to $850 -> Should include iPhone 15 Pro $699 and iPhone 16 Pro $799)
    res_price = http_client.get("/api/search/products?min_price=600&max_price=850")
    assert res_price.status_code == 200
    data_price = res_price.json()
    assert data_price["total"] >= 2
    for p in data_price["products"]:
        assert 600 <= p["price"] <= 850

    # 3. In-Stock Filter
    res_stock = http_client.get("/api/search/products?in_stock=true")
    assert res_stock.status_code == 200
    data_stock = res_stock.json()
    for p in data_stock["products"]:
        assert p["is_in_stock"] is True
        assert p["stock_quantity"] > 0

    # 4. Sorting: price_asc
    res_asc = http_client.get("/api/search/products?sort=price_asc&limit=10")
    assert res_asc.status_code == 200
    prices_asc = [p["price"] for p in res_asc.json()["products"]]
    assert prices_asc == sorted(prices_asc)

    # 5. Sorting: price_desc
    res_desc = http_client.get("/api/search/products?sort=price_desc&limit=10")
    assert res_desc.status_code == 200
    prices_desc = [p["price"] for p in res_desc.json()["products"]]
    assert prices_desc == sorted(prices_desc, reverse=True)


def test_actual_search_flow_pagination_and_empty(http_client):
    """Verify pagination mechanics, non-overlapping pages, and empty results."""
    # Page 1 (limit 3) vs Page 2 (limit 3)
    p1 = http_client.get("/api/search/products?page=1&limit=3").json()
    p2 = http_client.get("/api/search/products?page=2&limit=3").json()

    assert p1["page"] == 1
    assert p2["page"] == 2
    assert p1["limit"] == 3
    assert p2["limit"] == 3

    p1_ids = {p["id"] for p in p1["products"]}
    p2_ids = {p["id"] for p in p2["products"]}
    assert p1_ids.isdisjoint(p2_ids), "Page 1 and Page 2 results must be mutually exclusive"

    # Non-existent query string
    empty_res = http_client.get("/api/search/products?q=xyznonexistentterm987654").json()
    assert empty_res["total"] == 0
    assert empty_res["products"] == []
    assert empty_res["total_pages"] == 0

    # Parameter validation: invalid sort parameter returns 400 Bad Request
    err_sort = http_client.get("/api/search/products?sort=invalid_sort_mode")
    assert err_sort.status_code == 400

    # Negative price validation returns 422 Unprocessable Entity
    err_price = http_client.get("/api/search/products?min_price=-50")
    assert err_price.status_code == 422


# ==============================================================================
# 2. PRODUCT LIFECYCLE SYNCHRONIZATION AUDIT
# ==============================================================================

def test_full_product_lifecycle_synchronization(db_session, meili_index):
    """Test complete database-to-search lifecycle transitions for a seller product."""
    suffix = str(int(time.time()))[-6:]

    # 1. Setup an approved test seller and merchant shop
    test_user = User(
        name=f"Audit Merchant {suffix}",
        email=f"audit_merchant_{suffix}@markethub.test",
        hashed_password=hash_password("AuditPass123!"),
        role="SELLER",
    )
    db_session.add(test_user)
    db_session.flush()

    test_app = SellerApplication(
        user_id=test_user.id,
        shop_name=f"Audit Boutique {suffix}",
        business_address="100 Audit Way",
        phone="5550199",
        status="APPROVED",
    )
    db_session.add(test_app)
    db_session.flush()

    category = db_session.query(Category).first()
    assert category is not None

    test_product = None
    try:
        # 2. CREATE: Add a new eligible product
        test_product = Product(
            seller_id=test_user.id,
            category_id=category.id,
            name=f"Audit Mechanical Keyboard {suffix}",
            description="Premium tactile switches and PBT keycaps",
            price=Decimal("149.99"),
            stock_quantity=15,
            sku=f"KEY-{suffix}",
            is_active=True,
            moderation_status="APPROVED",
        )
        db_session.add(test_product)
        db_session.commit()
        db_session.refresh(test_product)

        # Sync to Meilisearch
        sync_product_to_meilisearch(db_session, test_product.id)
        doc_created = wait_for_meili_doc(meili_index, test_product.id, "name", test_product.name)
        assert doc_created is not None
        assert doc_created.name == f"Audit Mechanical Keyboard {suffix}"
        assert doc_created.price == 149.99
        assert doc_created.stock_quantity == 15
        assert doc_created.is_in_stock is True
        assert doc_created.availability_status == "IN_STOCK"
        assert doc_created.seller_name == f"Audit Boutique {suffix}"

        # 3. UPDATE: Change name and price
        test_product.name = f"Audit Mechanical Keyboard Pro {suffix}"
        test_product.price = Decimal("179.99")
        db_session.commit()
        sync_product_to_meilisearch(db_session, test_product.id)

        doc_updated = wait_for_meili_doc(meili_index, test_product.id, "price", 179.99)
        assert doc_updated.name == f"Audit Mechanical Keyboard Pro {suffix}"
        assert doc_updated.price == 179.99

        # 4. INVENTORY STOCK ADJUSTMENT: Sold-out products are removed from public search.
        test_product.stock_quantity = 0
        db_session.commit()
        sync_product_to_meilisearch(db_session, test_product.id)

        assert wait_for_meili_doc_absence(meili_index, test_product.id) is True

        # 5. DEACTIVATION: is_active = False -> Must be purged from Meilisearch
        test_product.is_active = False
        db_session.commit()
        sync_product_to_meilisearch(db_session, test_product.id)

        assert wait_for_meili_doc_absence(meili_index, test_product.id) is True, "Deactivated product must be deleted from index"

        # 6. REACTIVATION: is_active = True -> Must be re-indexed
        test_product.is_active = True
        test_product.stock_quantity = 10
        db_session.commit()
        sync_product_to_meilisearch(db_session, test_product.id)

        doc_restored = wait_for_meili_doc(meili_index, test_product.id, "name", test_product.name)
        assert doc_restored is not None
        assert doc_restored.is_in_stock is True

        # 7. ADMIN MODERATION: SUSPENDED -> Must be purged
        test_product.moderation_status = "SUSPENDED"
        db_session.commit()
        sync_product_to_meilisearch(db_session, test_product.id)
        assert wait_for_meili_doc_absence(meili_index, test_product.id) is True

        # Moderation approved -> restored
        test_product.moderation_status = "APPROVED"
        db_session.commit()
        sync_product_to_meilisearch(db_session, test_product.id)
        assert wait_for_meili_doc(meili_index, test_product.id) is not None

        # 8. SELLER APPLICATION REJECTION: Rejecting seller application purges their entire catalog
        test_app.status = "REJECTED"
        db_session.commit()
        sync_seller_products_to_meilisearch(db_session, test_user.id)
        assert wait_for_meili_doc_absence(meili_index, test_product.id) is True

        # 9. SELLER RE-APPROVAL: Re-approving restores their products
        test_app.status = "APPROVED"
        db_session.commit()
        sync_seller_products_to_meilisearch(db_session, test_user.id)
        assert wait_for_meili_doc(meili_index, test_product.id) is not None

        # 10. DELETE: Remove product from database and index
        pid = test_product.id
        remove_product_from_meilisearch(pid)
        assert wait_for_meili_doc_absence(meili_index, pid) is True
    finally:
        # Clean up DB records safely (flush product delete first to satisfy products_seller_id_fkey)
        try:
            if test_product and db_session.query(Product).filter(Product.id == test_product.id).first():
                remove_product_from_meilisearch(test_product.id)
                db_session.delete(test_product)
                db_session.flush()
            if db_session.query(SellerApplication).filter(SellerApplication.id == test_app.id).first():
                db_session.delete(test_app)
            if db_session.query(User).filter(User.id == test_user.id).first():
                db_session.delete(test_user)
            db_session.commit()
        except Exception:
            db_session.rollback()


# ==============================================================================
# 3. POSTGRESQL FALLBACK MECHANISM AUDIT
# ==============================================================================

def test_postgresql_fallback_when_meilisearch_offline(db_session):
    """Verify search gracefully falls back to PostgreSQL when Meilisearch is unreachable."""
    real_client = get_meilisearch_client()

    with patch.object(real_client, "index", side_effect=MeilisearchCommunicationError("Connection refused: 7700")):
        # 1. Search for 'Iphone' during simulated outage
        fallback_res = search_products(
            db=db_session,
            q="Iphone",
            sort="price_asc",
            page=1,
            limit=10,
        )

        assert fallback_res.total >= 4
        assert fallback_res.page == 1
        assert len(fallback_res.products) >= 4

        # Verify response schema fields match exactly
        for p in fallback_res.products:
            assert hasattr(p, "id")
            assert hasattr(p, "name")
            assert hasattr(p, "price")
            assert hasattr(p, "category_id")
            assert hasattr(p, "category_name")
            assert hasattr(p, "is_in_stock")
            assert hasattr(p, "availability_status")
            assert "iphone" in p.name.lower()

        # 2. Verify filter enforcement in fallback
        fallback_filtered = search_products(
            db=db_session,
            category_id=1,
            min_price=700.0,
            max_price=900.0,
            page=1,
            limit=10,
        )
        assert fallback_filtered.total >= 2
        for p in fallback_filtered.products:
            assert p.category_id == 1
            assert 700.0 <= p.price <= 900.0


# ==============================================================================
# 4. INDEX CONSISTENCY AUDIT
# ==============================================================================

def test_index_consistency_and_parity(db_session, meili_index):
    """Verify 100% data consistency between eligible PostgreSQL products and Meilisearch."""
    # 1. Eligible PostgreSQL product documents
    pg_docs = build_product_documents(db_session)
    pg_map = {d["id"]: d for d in pg_docs}
    eligible_pg_ids = set(pg_map.keys())

    # 2. Meilisearch indexed documents (dynamically scaled limit to capture full catalog)
    meili_fetch_limit = max(2000, len(eligible_pg_ids) + 200)
    meili_res = meili_index.get_documents({"limit": meili_fetch_limit})
    meili_docs = meili_res.results
    meili_map = {d.id: d.__dict__ for d in meili_docs}
    meili_ids = set(meili_map.keys())

    # Document Count Parity
    assert len(eligible_pg_ids) == len(meili_ids), (
        f"Mismatch in document counts: PostgreSQL has {len(eligible_pg_ids)}, Meilisearch has {len(meili_ids)}"
    )

    # Zero Missing Products
    missing_in_search = eligible_pg_ids - meili_ids
    assert len(missing_in_search) == 0, f"Products missing from Meilisearch: {missing_in_search}"

    # Zero Stale / Extra Products
    extra_in_search = meili_ids - eligible_pg_ids
    assert len(extra_in_search) == 0, f"Stale/ineligible documents in Meilisearch: {extra_in_search}"

    # Field-by-Field Parity for Every Document
    fields_to_check = [
        "name",
        "price",
        "category_id",
        "category_name",
        "category_slug",
        "seller_name",
        "stock_quantity",
        "is_in_stock",
        "availability_status",
    ]

    mismatches: list[str] = []
    for pid, pg_doc in pg_map.items():
        meili_doc = meili_map[pid]
        for field in fields_to_check:
            pg_val = pg_doc.get(field)
            meili_val = meili_doc.get(field)
            if pg_val != meili_val:
                mismatches.append(
                    f"Product #{pid} field '{field}' mismatch: PG='{pg_val}' vs MEILI='{meili_val}'"
                )

    assert len(mismatches) == 0, "Field parity mismatches found:\n" + "\n".join(mismatches)


# ==============================================================================
# 5. RELIABILITY & OUTBOX QUEUE AUDIT
# ==============================================================================

def test_reliability_and_outbox_queue_behavior(db_session):
    """Audit the failure isolation, retry mechanics, and in-memory queue behavior."""
    real_client = get_meilisearch_client()
    outbox.clear()

    # Verify that a Meilisearch failure during sync does NOT raise exception or abort
    with patch.object(real_client, "index", side_effect=MeilisearchCommunicationError("Simulated socket drop")):
        res = sync_product_to_meilisearch(db_session, 1)
        assert res.get("synced") is False, "Should report failure flag without throwing"
        assert res.get("status") == "queued_for_retry"

    # Verify job was enqueued in outbox
    status = outbox.get_status()
    assert status["pending"] == 1
    pending_jobs = outbox.get_pending_jobs()
    assert len(pending_jobs) == 1
    assert pending_jobs[0].entity_id == 1
    assert pending_jobs[0].action == "sync_product"
    assert "Simulated socket drop" in pending_jobs[0].last_error

    # Verify retry replays and marks as succeeded once connection is restored
    retry_report = retry_pending_syncs(db_session, wait=True)
    assert retry_report["succeeded"] == 1
    assert retry_report["failed"] == 0
    assert len(outbox.get_pending_jobs()) == 0

    # Architecture audit assertion: Verify outbox is an in-memory queue
    assert hasattr(outbox, "_jobs"), "Outbox uses in-memory dictionary structure (_jobs)"
    assert isinstance(outbox._jobs, dict), "In-memory queue is volatile across process restarts"


# ==============================================================================
# 6. PERFORMANCE & LATENCY BENCHMARKS
# ==============================================================================

def test_search_performance_benchmarks(db_session, http_client):
    """Benchmark query response times for autocomplete suggestions and full search."""
    # 1. Autocomplete Suggestion Query (Navbar simulation: limit 6)
    autocomplete_latencies: list[float] = []
    for _ in range(20):
        t0 = time.perf_counter()
        res = http_client.get("/api/search/products?q=iph&limit=6")
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert res.status_code == 200
        autocomplete_latencies.append(elapsed_ms)

    avg_autocomplete = sum(autocomplete_latencies) / len(autocomplete_latencies)
    min_autocomplete = min(autocomplete_latencies)
    max_autocomplete = max(autocomplete_latencies)

    # 2. Full Search with Filtering & Sorting (SearchResultsPage simulation)
    full_search_latencies: list[float] = []
    for _ in range(20):
        t0 = time.perf_counter()
        res = http_client.get("/api/search/products?q=Iphone&category_id=1&sort=price_asc&limit=12")
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert res.status_code == 200
        full_search_latencies.append(elapsed_ms)

    avg_full_search = sum(full_search_latencies) / len(full_search_latencies)

    # 3. PostgreSQL Fallback Latency
    fallback_latencies: list[float] = []
    real_client = get_meilisearch_client()
    with patch.object(real_client, "index", side_effect=MeilisearchCommunicationError("Benchmark fallback")):
        for _ in range(20):
            t0 = time.perf_counter()
            res = http_client.get("/api/search/products?q=Iphone&category_id=1&sort=price_asc&limit=12")
            elapsed_ms = (time.perf_counter() - t0) * 1000
            assert res.status_code == 200
            fallback_latencies.append(elapsed_ms)

    avg_fallback = sum(fallback_latencies) / len(fallback_latencies)

    # Ensure search latency is under acceptable local CPU test execution thresholds (< 5000ms)
    assert avg_autocomplete < 5000.0, f"Autocomplete average latency too high: {avg_autocomplete:.2f}ms"
    assert avg_full_search < 5000.0, f"Full search average latency too high: {avg_full_search:.2f}ms"

    print("\n" + "=" * 60)
    print("SEARCH LATENCY BENCHMARK RESULTS (20 iterations each)")
    print("=" * 60)
    print(f"Meilisearch Autocomplete (limit 6):   Avg: {avg_autocomplete:.2f}ms | Min: {min_autocomplete:.2f}ms | Max: {max_autocomplete:.2f}ms")
    print(f"Meilisearch Full Search (with filters): Avg: {avg_full_search:.2f}ms")
    print(f"PostgreSQL Fallback Search:             Avg: {avg_fallback:.2f}ms")
    print("=" * 60)
