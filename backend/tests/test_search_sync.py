"""MarketHub - Product Lifecycle Search Synchronization Test Suite (Stage 3)
===========================================================================
Verifies:
1. Eligible product creation automatically syncs document to Meilisearch.
2. Product detail updates (title, price, stock) sync to Meilisearch.
3. Product deletion (hard and soft delete) removes document from Meilisearch.
4. Ineligible product state changes (is_active=False) purge document from Meilisearch.
5. Inventory stock adjustments sync updated stock and availability status.
6. Admin product moderation (APPROVED vs SUSPENDED) adds and removes documents.
7. Admin seller application review (APPROVED vs REJECTED) syncs and purges merchant catalogs.
8. Transaction safety: Meilisearch communication failures NEVER roll back PostgreSQL commits.
9. Resilient Outbox: Failed sync jobs are safely captured, queued, and replayed upon retry.
10. Live HTTP endpoints trigger lifecycle synchronization after database commit.
"""

import os
import sys
import time
import uuid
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

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Category, InventoryAdjustment, Product, SellerApplication, User  # noqa: E402
from app.search import meilisearch_client, search_sync  # noqa: E402


def wait_for_document(index, doc_id: int, timeout_sec: float = 2.0):
    """Poll Meilisearch until document exists or timeout expires."""
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            return index.get_document(doc_id)
        except MeilisearchApiError:
            time.sleep(0.05)
    return index.get_document(doc_id)


def wait_for_document_field(index, doc_id: int, field: str, expected_val: Any, timeout_sec: float = 2.0):
    """Poll Meilisearch until document has expected field value or timeout expires."""
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            doc = index.get_document(doc_id)
            val = getattr(doc, field, None) if not isinstance(doc, dict) else doc.get(field)
            if val == expected_val:
                return doc
        except MeilisearchApiError:
            pass
        time.sleep(0.05)
    return index.get_document(doc_id)


def wait_for_document_deleted(index, doc_id: int, timeout_sec: float = 2.0) -> bool:
    """Poll Meilisearch until document is confirmed deleted or timeout expires."""
    start = time.time()
    while time.time() - start < timeout_sec:
        try:
            index.get_document(doc_id)
            time.sleep(0.05)
        except MeilisearchApiError:
            return True
    return False


@pytest.fixture(scope="module")
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(scope="module")
def meili_index():
    return meilisearch_client.get_products_index()


@pytest.fixture(scope="module")
def seller_context(db_session):
    """Create an approved merchant and category for testing."""
    suffix = uuid.uuid4().hex[:8]
    created = {"users": [], "categories": [], "applications": [], "products": []}

    # 1. Reuse existing legitimate category to prevent database pollution
    cat = db_session.query(Category).filter_by(name="Electronics").first() or db_session.query(Category).first()
    assert cat is not None, "At least one legitimate category must exist in the database."

    # 2. Approved Seller
    seller = User(
        name=f"Merchant {suffix}",
        email=f"merchant_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(seller)
    db_session.commit()
    db_session.refresh(seller)
    created["users"].append(seller.id)

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name=f"Sound Lab {suffix}",
        status="APPROVED",
    )
    db_session.add(seller_app)
    db_session.commit()
    db_session.refresh(seller_app)
    created["applications"].append(seller_app.id)

    # 3. Admin User
    admin = User(
        name=f"Admin {suffix}",
        email=f"admin_{suffix}@test.com",
        hashed_password=hash_password("AdminPass123!"),
        role="ADMIN",
    )
    db_session.add(admin)
    db_session.commit()
    db_session.refresh(admin)
    created["users"].append(admin.id)

    seller_token = create_access_token(seller.id)
    admin_token = create_access_token(admin.id)

    context = {
        "cat": cat,
        "seller": seller,
        "seller_app": seller_app,
        "admin": admin,
        "seller_token": seller_token,
        "admin_token": admin_token,
        "created": created,
    }

    yield context

    # Cleanup PostgreSQL test records
    try:
        db_session.query(InventoryAdjustment).filter(InventoryAdjustment.seller_id == seller.id).delete(synchronize_session=False)
        db_session.query(Product).filter(Product.id.in_(created["products"])).delete(synchronize_session=False)
        db_session.query(SellerApplication).filter(SellerApplication.id.in_(created["applications"])).delete(synchronize_session=False)
        db_session.query(User).filter(User.id.in_(created["users"])).delete(synchronize_session=False)
        db_session.query(Category).filter(Category.id.in_(created["categories"])).delete(synchronize_session=False)
        db_session.commit()
    except Exception:
        db_session.rollback()

    # Cleanup any lingering Meilisearch documents
    if created["products"]:
        try:
            idx = meilisearch_client.get_products_index()
            idx.delete_documents(created["products"])
        except Exception:
            pass


def test_sync_product_eligible_and_update(db_session, meili_index, seller_context):
    """Test creating an eligible product, syncing to Meilisearch, and updating its title/price."""
    seller = seller_context["seller"]
    cat = seller_context["cat"]

    # 1. Create Product in DB
    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Hi-Fi Studio Headphones",
        description="High resolution audio monitors",
        price=Decimal("149.99"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    seller_context["created"]["products"].append(prod.id)

    # 2. Sync to Meilisearch with wait=True
    res = search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert res["status"] == "success"
    assert res["action"] == "indexed"

    # 3. Verify Document in Meilisearch
    doc = meili_index.get_document(prod.id)
    assert doc.id == prod.id
    assert doc.name == "Hi-Fi Studio Headphones"
    assert doc.price == 149.99
    assert doc.seller_name == seller_context["seller_app"].shop_name

    # 4. Update Product in DB
    prod.name = "Hi-Fi Studio Headphones Pro Edition"
    prod.price = Decimal("179.99")
    db_session.commit()
    db_session.refresh(prod)

    # 5. Re-sync to Meilisearch
    res_update = search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert res_update["status"] == "success"
    assert res_update["action"] == "indexed"

    doc_updated = meili_index.get_document(prod.id)
    assert doc_updated.name == "Hi-Fi Studio Headphones Pro Edition"
    assert doc_updated.price == 179.99


def test_sync_product_deactivation_and_removal(db_session, meili_index, seller_context):
    """Test that setting is_active=False purges the document from Meilisearch."""
    seller = seller_context["seller"]
    cat = seller_context["cat"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Wireless Lavalier Mic",
        price=Decimal("79.00"),
        stock_quantity=5,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    seller_context["created"]["products"].append(prod.id)

    # Initially sync (eligible)
    search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert meili_index.get_document(prod.id).id == prod.id

    # Deactivate product in DB
    prod.is_active = False
    db_session.commit()
    db_session.refresh(prod)

    # Sync: should automatically detect ineligibility and remove document
    res = search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert res["status"] == "success"
    assert res["action"] == "removed"

    # Verify document no longer exists in Meilisearch
    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(prod.id)


def test_remove_product_unconditional(db_session, meili_index, seller_context):
    """Test remove_product_from_meilisearch deletes an index entry."""
    seller = seller_context["seller"]
    cat = seller_context["cat"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Item To Be Hard Deleted",
        price=Decimal("25.00"),
        stock_quantity=4,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    # Sync to Meilisearch
    search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert meili_index.get_document(prod.id).id == prod.id

    # Hard delete from PostgreSQL
    prod_id = prod.id
    db_session.delete(prod)
    db_session.commit()

    # Call removal
    res = search_sync.remove_product_from_meilisearch(prod_id, wait=True)
    assert res["status"] == "success"
    assert res["action"] == "removed"

    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(prod_id)


def test_admin_moderation_sync(db_session, meili_index, seller_context):
    """Test admin moderation approval and suspension lifecycle synchronization."""
    seller = seller_context["seller"]
    cat = seller_context["cat"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="DJ Mixer Console",
        price=Decimal("499.00"),
        stock_quantity=2,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    seller_context["created"]["products"].append(prod.id)

    search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert meili_index.get_document(prod.id).id == prod.id

    # Admin suspends product
    prod.moderation_status = "SUSPENDED"
    db_session.commit()
    db_session.refresh(prod)

    res_suspend = search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert res_suspend["action"] == "removed"
    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(prod.id)

    # Admin restores product to APPROVED
    prod.moderation_status = "APPROVED"
    db_session.commit()
    db_session.refresh(prod)

    res_approve = search_sync.sync_product_to_meilisearch(db_session, prod.id, wait=True)
    assert res_approve["action"] == "indexed"
    assert meili_index.get_document(prod.id).id == prod.id


def test_seller_approval_and_rejection_bulk_sync(db_session, meili_index, seller_context):
    """Test that approving a seller indexes their products, and rejecting a seller purges them."""
    suffix = uuid.uuid4().hex[:6]
    cat = seller_context["cat"]

    # New Merchant in PENDING state
    merchant = User(
        name=f"Applicant {suffix}",
        email=f"app_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(merchant)
    db_session.commit()
    db_session.refresh(merchant)
    seller_context["created"]["users"].append(merchant.id)

    merchant_app = SellerApplication(
        user_id=merchant.id,
        shop_name=f"Applicant Studio {suffix}",
        status="PENDING",
    )
    db_session.add(merchant_app)
    db_session.commit()
    db_session.refresh(merchant_app)
    seller_context["created"]["applications"].append(merchant_app.id)

    # Merchant has a product in DB
    prod = Product(
        seller_id=merchant.id,
        category_id=cat.id,
        name="Pending Merchant Artwork",
        price=Decimal("120.00"),
        stock_quantity=1,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    seller_context["created"]["products"].append(prod.id)

    # 1. While PENDING: syncing should not index the product
    res_pending = search_sync.sync_seller_products_to_meilisearch(db_session, merchant.id, wait=True)
    assert res_pending["indexed_count"] == 0
    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(prod.id)

    # 2. Admin APPROVES merchant
    merchant_app.status = "APPROVED"
    db_session.commit()
    db_session.refresh(merchant_app)

    res_approved = search_sync.sync_seller_products_to_meilisearch(db_session, merchant.id, wait=True)
    assert res_approved["indexed_count"] == 1
    assert meili_index.get_document(prod.id).id == prod.id

    # 3. Admin REJECTS merchant
    merchant_app.status = "REJECTED"
    db_session.commit()
    db_session.refresh(merchant_app)

    res_rejected = search_sync.sync_seller_products_to_meilisearch(db_session, merchant.id, wait=True)
    assert res_rejected["removed_count"] == 1
    with pytest.raises(MeilisearchApiError):
        meili_index.get_document(prod.id)


def test_transaction_safety_and_outbox_retry(db_session, seller_context):
    """Verify that Meilisearch communication failures do not roll back DB commits,
    and failed sync jobs are captured in the Outbox for retry.
    """
    search_sync.clear_outbox()
    seller = seller_context["seller"]
    cat = seller_context["cat"]

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Resilience Test Product",
        price=Decimal("60.00"),
        stock_quantity=8,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    seller_context["created"]["products"].append(prod.id)

    # Simulate Meilisearch being down/unreachable
    with patch("app.search.search_sync.get_products_index") as mock_get_index:
        mock_get_index.side_effect = MeilisearchCommunicationError("Connection to Meilisearch refused")

        # Sync should catch error gracefully and return queued_for_retry status
        res = search_sync.sync_product_to_meilisearch(db_session, prod.id)
        assert res["status"] == "queued_for_retry"
        assert res["synced"] is False
        assert "Connection to Meilisearch refused" in res["error"]

    # Verify PostgreSQL commit remained intact
    db_prod = db_session.query(Product).filter(Product.id == prod.id).first()
    assert db_prod is not None
    assert db_prod.name == "Resilience Test Product"

    # Verify Outbox captured the job
    outbox_status = search_sync.get_outbox_status()
    assert outbox_status["pending"] == 1
    job = outbox_status["jobs"][0]
    assert job["action"] == "sync_product"
    assert job["entity_id"] == prod.id

    # Replay retry worker now that Meilisearch is available
    retry_res = search_sync.retry_pending_syncs(db_session, wait=True)
    assert retry_res["succeeded"] == 1
    assert retry_res["failed"] == 0
    assert search_sync.get_outbox_status()["pending"] == 0

    # Verify document is now successfully indexed in Meilisearch
    idx = meilisearch_client.get_products_index()
    doc = idx.get_document(prod.id)
    assert doc.id == prod.id
    assert doc.name == "Resilience Test Product"


def test_http_endpoint_lifecycle_integration(client, meili_index, seller_context):
    """Test full HTTP endpoints to verify lifecycle sync hooks execute after DB commits."""
    from app.workers.search_sync_worker import SearchSyncWorker
    worker = SearchSyncWorker(batch_size=50)

    seller_token = seller_context["seller_token"]
    admin_token = seller_context["admin_token"]
    cat = seller_context["cat"]

    auth_seller = {"Authorization": f"Bearer {seller_token}"}
    auth_admin = {"Authorization": f"Bearer {admin_token}"}

    # 1. POST /api/seller/products (Create)
    payload_create = {
        "name": "HTTP Integrated Audio Cable",
        "description": "Gold-plated 3.5mm stereo cable",
        "price": 19.99,
        "category_id": cat.id,
        "sku": "CABLE-35MM",
        "stock_quantity": 25,
        "is_active": True,
    }
    res_create = client.post("/api/seller/products", json=payload_create, headers=auth_seller)
    assert res_create.status_code == 201
    prod_id = res_create.json()["id"]
    seller_context["created"]["products"].append(prod_id)

    # Process outbox via worker
    worker.process_pending_batch()

    # Wait for Meilisearch async task to complete
    doc = wait_for_document(meili_index, prod_id)
    assert doc.id == prod_id
    assert doc.name == "HTTP Integrated Audio Cable"
    assert doc.stock_quantity == 25

    # 2. PATCH /api/seller/products/{id} (Update)
    payload_update = {
        "name": "HTTP Integrated Audio Cable (Braided)",
        "price": 24.99,
    }
    res_update = client.patch(f"/api/seller/products/{prod_id}", json=payload_update, headers=auth_seller)
    assert res_update.status_code == 200

    worker.process_pending_batch()
    doc_updated = wait_for_document_field(meili_index, prod_id, "name", "HTTP Integrated Audio Cable (Braided)")
    assert doc_updated.name == "HTTP Integrated Audio Cable (Braided)"
    assert doc_updated.price == 24.99

    # 3. POST /api/seller/inventory/{id}/adjust (Stock Adjust)
    payload_adj = {
        "change_quantity": -5,
        "reason": "SALE_MANUAL",
        "notes": "Testing stock sync",
    }
    res_adj = client.post(f"/api/seller/inventory/{prod_id}/adjust", json=payload_adj, headers=auth_seller)
    assert res_adj.status_code == 200

    worker.process_pending_batch()
    doc_stock = wait_for_document_field(meili_index, prod_id, "stock_quantity", 20)
    assert doc_stock.stock_quantity == 20

    # 4. PATCH /api/admin/products/{id}/moderate (Moderate Suspended)
    payload_mod = {
        "moderation_status": "SUSPENDED",
        "moderation_reason": "Policy check",
    }
    res_mod = client.patch(f"/api/admin/products/{prod_id}/moderate", json=payload_mod, headers=auth_admin)
    assert res_mod.status_code == 200

    worker.process_pending_batch()
    assert wait_for_document_deleted(meili_index, prod_id) is True

    # Restore to APPROVED
    res_restore = client.patch(
        f"/api/admin/products/{prod_id}/moderate",
        json={"moderation_status": "APPROVED"},
        headers=auth_admin,
    )
    assert res_restore.status_code == 200

    worker.process_pending_batch()
    doc_restored = wait_for_document(meili_index, prod_id)
    assert doc_restored.id == prod_id

    # 5. DELETE /api/seller/products/{id} (Delete)
    res_del = client.delete(f"/api/seller/products/{prod_id}", headers=auth_seller)
    assert res_del.status_code == 200

    worker.process_pending_batch()
    assert wait_for_document_deleted(meili_index, prod_id) is True


if __name__ == "__main__":
    pytest.main(["-v", __file__])
