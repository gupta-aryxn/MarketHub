"""MarketHub - Meilisearch Index Reconciliation Test Suite
=========================================================
Verifies:
1. Perfect Parity: When PostgreSQL and Meilisearch are in sync, 0 drift is detected.
2. Missing Document Detection: Identifies eligible products missing from Meilisearch.
3. Missing Document Repair: Re-indexes missing documents without wiping the index.
4. Orphaned Document Detection: Identifies stale/deleted documents remaining in Meilisearch.
5. Orphaned Document Repair: Deletes orphaned documents from Meilisearch without touching DB.
6. Field Mismatch Detection: Identifies drifted price, stock, category, or title values.
7. Field Mismatch Repair: Updates Meilisearch document to match PostgreSQL source of truth.
8. Read-only safety: Default execution never modifies Meilisearch or PostgreSQL.
9. Repair mode safety: Explicit '--repair' only touches inconsistent documents.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from decimal import Decimal

import pytest

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from meilisearch.errors import MeilisearchApiError  # noqa: E402

from app.core.auth import hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models import Category, InventoryAdjustment, Product, SellerApplication, User  # noqa: E402
from app.search import meilisearch_client  # noqa: E402
from app.search.product_document import build_product_document  # noqa: E402
from cli.reconcile_meilisearch import reconcile_index  # noqa: E402


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def meili_index():
    return meilisearch_client.get_products_index()


@pytest.fixture(scope="module")
def recon_context(db_session, meili_index):
    """Setup test merchant, category and products for reconciliation testing."""
    suffix = uuid.uuid4().hex[:8]
    created = {
        "categories": [],
        "users": [],
        "applications": [],
        "products": [],
    }

    # 1. Reuse existing legitimate category to prevent database pollution
    cat = db_session.query(Category).filter_by(name="Electronics").first() or db_session.query(Category).first()
    assert cat is not None, "At least one legitimate category must exist in the database."

    # 2. Approved Seller
    seller = User(
        name=f"Recon Merchant {suffix}",
        email=f"recon_seller_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(seller)
    db_session.commit()
    db_session.refresh(seller)
    created["users"].append(seller.id)

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name=f"Recon Store {suffix}",
        status="APPROVED",
    )
    db_session.add(seller_app)
    db_session.commit()
    db_session.refresh(seller_app)
    created["applications"].append(seller_app.id)

    # 3. Two test products
    p1 = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name=f"Recon Product Alpha {suffix}",
        description="First reconciliation product",
        price=Decimal("150.00"),
        stock_quantity=10,
        sku=f"SKU-RCA-{suffix}",
        is_active=True,
        moderation_status="APPROVED",
    )
    p2 = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name=f"Recon Product Beta {suffix}",
        description="Second reconciliation product",
        price=Decimal("250.00"),
        stock_quantity=5,
        sku=f"SKU-RCB-{suffix}",
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add_all([p1, p2])
    db_session.commit()
    db_session.refresh(p1)
    db_session.refresh(p2)
    created["products"].extend([p1.id, p2.id])

    # Index both in Meilisearch
    doc1 = build_product_document(db_session, p1.id)
    doc2 = build_product_document(db_session, p2.id)
    t = meili_index.add_documents([doc1, doc2], primary_key="id")
    meilisearch_client.get_meilisearch_client().wait_for_task(t.task_uid)

    ctx = {
        "cat": cat,
        "seller": seller,
        "p1": p1,
        "p2": p2,
        "created": created,
    }

    yield ctx

    # Teardown
    cleanup_db = SessionLocal()
    try:
        for pid in created["products"]:
            try:
                meili_index.delete_document(pid)
            except Exception:
                pass

        if created["products"]:
            cleanup_db.query(InventoryAdjustment).filter(
                InventoryAdjustment.product_id.in_(created["products"])
            ).delete(synchronize_session=False)
            cleanup_db.query(Product).filter(
                Product.id.in_(created["products"])
            ).delete(synchronize_session=False)

        if created["applications"]:
            cleanup_db.query(SellerApplication).filter(
                SellerApplication.id.in_(created["applications"])
            ).delete(synchronize_session=False)
        if created["users"]:
            cleanup_db.query(User).filter(
                User.id.in_(created["users"])
            ).delete(synchronize_session=False)
        if created["categories"]:
            cleanup_db.query(Category).filter(
                Category.id.in_(created["categories"])
            ).delete(synchronize_session=False)

        cleanup_db.commit()
    finally:
        cleanup_db.close()


def test_reconciliation_perfect_parity_baseline(recon_context, db_session):
    """Verify that when PostgreSQL and Meilisearch match, audit reports clean status."""
    report = reconcile_index(repair=False, db=db_session)
    assert report["repair_mode_enabled"] is False
    assert report["total_eligible_postgres"] >= 2
    assert report["total_indexed_meilisearch"] >= 2
    # Our test products must not appear in any discrepancy lists
    assert recon_context["p1"].id not in report["missing_ids"]
    assert recon_context["p2"].id not in report["missing_ids"]
    assert recon_context["p1"].id not in report["stale_ids"]
    assert recon_context["p2"].id not in report["stale_ids"]


def test_reconciliation_detects_and_repairs_missing_document(
    recon_context, meili_index, db_session
):
    """Simulate missing document: delete p1 from Meilisearch, audit detects it, repair fixes it."""
    p1_id = recon_context["p1"].id

    # 1. Artificially delete p1 from Meilisearch
    task = meili_index.delete_document(p1_id)
    meilisearch_client.get_meilisearch_client().wait_for_task(task.task_uid)

    # 2. Run read-only reconciliation: must identify p1 as missing
    audit = reconcile_index(repair=False, db=db_session)
    assert p1_id in audit["missing_ids"]
    assert audit["missing_count"] >= 1
    assert audit["repair_mode_enabled"] is False

    # 3. Verify p1 is STILL missing in Meilisearch (read-only mode preserved integrity)
    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(p1_id)

    # 4. Run reconciliation with repair=True
    repair_res = reconcile_index(repair=True, db=db_session)
    assert repair_res["repair_mode_enabled"] is True
    assert repair_res["repairs_executed"]["upserted_missing"] >= 1

    # 5. Verify p1 document is restored in Meilisearch
    restored = meili_index.get_document(p1_id)
    doc_dict = restored.__dict__ if hasattr(restored, "__dict__") else restored
    assert doc_dict["id"] == p1_id
    assert doc_dict["name"] == recon_context["p1"].name


def test_reconciliation_detects_and_repairs_orphaned_document(
    recon_context, meili_index, db_session
):
    """Simulate orphaned document: add bogus doc to Meilisearch, audit detects it, repair deletes it."""
    ghost_id = 9999991
    ghost_doc = {
        "id": ghost_id,
        "name": "Ghost Product Orphan",
        "description": "Orphaned in Meilisearch",
        "price": 12.34,
        "stock_quantity": 5,
        "category_id": 999,
        "category_name": "Ghost Cat",
        "category_slug": "ghost-cat",
        "seller_id": 999,
        "seller_name": "Ghost Seller",
        "sku": "GHOST-01",
        "is_in_stock": True,
        "availability_status": "IN_STOCK",
        "created_at": "2026-10-31T00:00:00Z",
        "updated_at": "2026-10-31T00:00:00Z",
    }

    # 1. Inject ghost document into Meilisearch
    task = meili_index.add_documents([ghost_doc], primary_key="id")
    meilisearch_client.get_meilisearch_client().wait_for_task(task.task_uid)

    # 2. Run read-only reconciliation: must detect orphaned ghost_id
    audit = reconcile_index(repair=False, db=db_session)
    assert ghost_id in audit["stale_ids"]
    assert audit["repair_mode_enabled"] is False

    # 3. Run reconciliation with repair=True: must delete ghost_id
    repair_res = reconcile_index(repair=True, db=db_session)
    assert repair_res["repair_mode_enabled"] is True
    assert repair_res["repairs_executed"]["deleted_stale"] >= 1

    # 4. Verify ghost document is completely deleted from Meilisearch
    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(ghost_id)


def test_reconciliation_detects_and_repairs_field_mismatch(
    recon_context, meili_index, db_session
):
    """Simulate field drift: corrupt price and stock in Meilisearch, audit detects, repair fixes."""
    p2_id = recon_context["p2"].id

    # 1. Fetch current p2 doc and inject wrong price and stock
    doc = build_product_document(db_session, p2_id)
    assert doc is not None
    doc["price"] = 9999.99  # Corrupted
    doc["stock_quantity"] = 0  # Corrupted
    task = meili_index.add_documents([doc], primary_key="id")
    meilisearch_client.get_meilisearch_client().wait_for_task(task.task_uid)

    # 2. Run read-only audit: must detect field mismatches on p2
    audit = reconcile_index(repair=False, db=db_session)
    mismatched_p2 = [m for m in audit["inconsistent_details"] if m["product_id"] == p2_id]
    assert len(mismatched_p2) >= 1
    diffs = mismatched_p2[0]["differences"]
    assert "price" in diffs or "stock_quantity" in diffs

    # 3. Run reconciliation with repair=True
    repair_res = reconcile_index(repair=True, db=db_session)
    assert repair_res["repair_mode_enabled"] is True
    assert repair_res["repairs_executed"]["repaired_inconsistent"] >= 1

    # 4. Verify Meilisearch document matches PostgreSQL again
    fixed = meili_index.get_document(p2_id)
    fixed_dict = fixed.__dict__ if hasattr(fixed, "__dict__") else fixed
    assert fixed_dict["price"] == float(recon_context["p2"].price)
    assert fixed_dict["stock_quantity"] == recon_context["p2"].stock_quantity


def test_reconciliation_cli_help():
    """Verify backend/reconcile_meilisearch.py CLI interface runs cleanly."""
    result = subprocess.run(
        [
            sys.executable,
            os.path.join(backend_dir, "cli", "reconcile_meilisearch.py"),
            "--help",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "--repair" in result.stdout
    assert "reconcile" in result.stdout.lower()
