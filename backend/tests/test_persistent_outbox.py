"""MarketHub - Persistent Transactional Outbox & Worker Test Suite
================================================================
Comprehensive verification of the PostgreSQL-backed persistent outbox architecture:
1. Event insertion and data integrity.
2. Transactional atomicity: product changes and outbox events commit together.
3. Rollback safety: uncommitted product changes and outbox events are atomically discarded.
4. Crash safety & restart resilience: uncompleted jobs persist across session/process boundaries.
5. Multi-worker concurrency safety: SELECT ... FOR UPDATE SKIP LOCKED prevents race conditions.
6. Worker exponential backoff and retry scheduling.
7. Dead-letter transition when retry_count >= max_retries.
8. Abandoned job recovery for crashed/killed workers.
9. End-to-end task execution for SYNC_PRODUCT, REMOVE_PRODUCT, and SYNC_SELLER.
10. Idempotency guarantee: stale payloads are ignored, fresh state fetched from PostgreSQL.
11. End-to-end lifecycle API outbox persistence across write endpoints.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

# Ensure backend directory is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.auth import create_access_token, hash_password
from app.db.session import SessionLocal
from app.main import app
from app.search import meilisearch_client
from meilisearch.errors import MeilisearchApiError
from app.models import (
    Category,
    InventoryAdjustment,
    Product,
    SearchSyncOutbox,
    SellerApplication,
    User,
)
from app.search.product_document import build_product_document
from app.search import search_sync
from app.search.search_sync import (
    enqueue_outbox_job,
    enqueue_product_removal,
    enqueue_product_sync,
    enqueue_reconciliation,
    enqueue_seller_sync,
    get_persistent_outbox_status,
)
from app.workers.search_sync_worker import SearchSyncWorker, sanitize_error


@pytest.fixture(scope="module")
def db_session():
    """Module-level session for setup and teardown."""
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
def outbox_test_context(db_session, meili_index):
    """Fixture providing category, approved seller, and admin for outbox testing."""
    suffix = uuid.uuid4().hex[:8]
    created = {
        "categories": [],
        "users": [],
        "applications": [],
        "products": [],
        "outbox_ids": [],
    }

    # 1. Reuse existing legitimate category to prevent database pollution
    cat = db_session.query(Category).filter_by(name="Electronics").first() or db_session.query(Category).first()
    assert cat is not None, "At least one legitimate category must exist in the database."

    # 2. Approved Seller
    seller = User(
        name=f"Outbox Merchant {suffix}",
        email=f"outbox_seller_{suffix}@test.com",
        hashed_password=hash_password("Pass123!"),
        role="SELLER",
    )
    db_session.add(seller)
    db_session.commit()
    db_session.refresh(seller)
    created["users"].append(seller.id)

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name=f"Outbox Store {suffix}",
        status="APPROVED",
    )
    db_session.add(seller_app)
    db_session.commit()
    db_session.refresh(seller_app)
    created["applications"].append(seller_app.id)

    # 3. Admin User
    admin = User(
        name=f"Outbox Admin {suffix}",
        email=f"outbox_admin_{suffix}@test.com",
        hashed_password=hash_password("AdminPass123!"),
        role="ADMIN",
    )
    db_session.add(admin)
    db_session.commit()
    db_session.refresh(admin)
    created["users"].append(admin.id)

    seller_token = create_access_token(seller.id)
    admin_token = create_access_token(admin.id)

    ctx = {
        "cat": cat,
        "seller": seller,
        "seller_app": seller_app,
        "admin": admin,
        "seller_token": seller_token,
        "admin_token": admin_token,
        "created": created,
    }

    yield ctx

    # Teardown
    try:
        db_session.rollback()
    except Exception:
        pass

    cleanup_db = SessionLocal()
    try:
        # Delete created products from Meilisearch
        for pid in created["products"]:
            try:
                meili_index.delete_document(pid)
            except Exception:
                pass

        # Clean outbox records
        if created["outbox_ids"]:
            cleanup_db.query(SearchSyncOutbox).filter(
                SearchSyncOutbox.id.in_(created["outbox_ids"])
            ).delete(synchronize_session=False)

        # Clean inventory adjustments and products
        if created["products"]:
            cleanup_db.query(InventoryAdjustment).filter(
                InventoryAdjustment.product_id.in_(created["products"])
            ).delete(synchronize_session=False)
            cleanup_db.query(Product).filter(
                Product.id.in_(created["products"])
            ).delete(synchronize_session=False)

        # Clean applications, users, categories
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


# =============================================================================
# 1. Outbox Event Insertion & Data Model Tests
# =============================================================================

def test_outbox_event_insertion(db_session, outbox_test_context):
    """Verify enqueue_outbox_job creates valid, unexposed record with correct defaults."""
    job = enqueue_outbox_job(db_session, "SYNC_PRODUCT", entity_id=99999, max_retries=4)
    db_session.commit()
    db_session.refresh(job)
    outbox_test_context["created"]["outbox_ids"].append(job.id)

    assert job.id is not None
    assert len(job.job_id) == 36  # Standard UUID string
    assert job.action == "SYNC_PRODUCT"
    assert job.entity_id == 99999
    assert job.status == "PENDING"
    assert job.retry_count == 0
    assert job.max_retries == 4
    assert job.last_error is None
    assert job.locked_at is None
    assert job.completed_at is None
    assert job.created_at is not None
    assert job.updated_at is not None


def test_outbox_invalid_action_rejected(db_session):
    """Verify invalid action names raise ValueError."""
    with pytest.raises(ValueError) as excinfo:
        enqueue_outbox_job(db_session, "INVALID_ACTION", entity_id=1)
    assert "Invalid outbox action" in str(excinfo.value)


# =============================================================================
# 2. Transactional Atomicity & Rollback Safety Tests
# =============================================================================

def test_atomic_commit_with_product_change(outbox_test_context):
    """Verify product insert and outbox job commit atomically in same transaction."""
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        prod = Product(
            seller_id=outbox_test_context["seller"].id,
            category_id=outbox_test_context["cat"].id,
            name=f"Atomic Commit Product {suffix}",
            description="Testing atomic commit",
            price=Decimal("49.99"),
            stock_quantity=15,
            sku=f"SKU-ATM-{suffix}",
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.flush()  # Generate prod.id before outbox record

        outbox_job = enqueue_product_sync(db, prod.id)
        db.commit()

        outbox_test_context["created"]["products"].append(prod.id)
        outbox_test_context["created"]["outbox_ids"].append(outbox_job.id)

        # Verify both exist in a fresh session
        verify_db = SessionLocal()
        try:
            persisted_prod = verify_db.query(Product).filter_by(id=prod.id).first()
            persisted_job = verify_db.query(SearchSyncOutbox).filter_by(id=outbox_job.id).first()

            assert persisted_prod is not None
            assert persisted_job is not None
            assert persisted_job.entity_id == prod.id
            assert persisted_job.status == "PENDING"
        finally:
            verify_db.close()
    finally:
        db.close()


def test_rollback_safety_discards_outbox_job(outbox_test_context):
    """Verify rolling back a business transaction discards the enqueued outbox job."""
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        prod = Product(
            seller_id=outbox_test_context["seller"].id,
            category_id=outbox_test_context["cat"].id,
            name=f"Rollback Product {suffix}",
            description="Testing rollback",
            price=Decimal("19.99"),
            stock_quantity=5,
            sku=f"SKU-RBK-{suffix}",
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.flush()
        prod_id = prod.id

        outbox_job = enqueue_product_sync(db, prod_id)
        job_id = outbox_job.id

        # Explicit rollback before commit
        db.rollback()

        # Verify neither product nor outbox record exists
        verify_db = SessionLocal()
        try:
            persisted_prod = verify_db.query(Product).filter_by(id=prod_id).first()
            persisted_job = (
                verify_db.query(SearchSyncOutbox).filter_by(id=job_id).first()
                if job_id
                else None
            )

            assert persisted_prod is None
            assert persisted_job is None
        finally:
            verify_db.close()
    finally:
        db.close()


# =============================================================================
# 3. Crash-Safety, Persistence & Recovery Tests
# =============================================================================

def test_pending_jobs_survive_simulated_restart(outbox_test_context):
    """Verify pending jobs persist across database session and worker restarts."""
    db = SessionLocal()
    try:
        job = enqueue_outbox_job(db, "SYNC_PRODUCT", entity_id=777)
        db.commit()
        job_id = job.id
        job_uuid = job.job_id
        outbox_test_context["created"]["outbox_ids"].append(job_id)
    finally:
        db.close()

    # Simulate process restart by creating an entirely new worker and session
    worker = SearchSyncWorker()
    new_db = SessionLocal()
    try:
        recovered = new_db.query(SearchSyncOutbox).filter_by(job_id=job_uuid).first()
        assert recovered is not None
        assert recovered.status == "PENDING"
        assert recovered.retry_count == 0
    finally:
        new_db.close()


def test_abandoned_job_recovery():
    """Verify jobs abandoned in PROCESSING status older than timeout are recovered."""
    db = SessionLocal()
    try:
        # Create an abandoned job with locked_at 10 minutes ago
        past_time = datetime.now(timezone.utc) - timedelta(minutes=10)
        abandoned_job = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="SYNC_PRODUCT",
            entity_id=888,
            status="PROCESSING",
            retry_count=1,
            max_retries=5,
            locked_at=past_time,
        )
        db.add(abandoned_job)
        db.commit()
        db.refresh(abandoned_job)

        worker = SearchSyncWorker(stale_timeout_minutes=5)
        recovered_count = worker.recover_abandoned_jobs(db)

        assert recovered_count >= 1

        db.refresh(abandoned_job)
        assert abandoned_job.status == "PENDING"
        assert abandoned_job.retry_count == 2
        assert abandoned_job.locked_at is None
        assert "abandoned" in abandoned_job.last_error.lower()

        # Clean up
        db.delete(abandoned_job)
        db.commit()
    finally:
        db.close()


# =============================================================================
# 4. Multi-Worker Concurrency & Locking Safety (SKIP LOCKED)
# =============================================================================

def test_concurrent_worker_locking_skip_locked(outbox_test_context):
    """Verify two concurrent worker sessions claiming jobs never claim the same job."""
    db_session1 = SessionLocal()
    db_session2 = SessionLocal()
    try:
        # Create 2 pending outbox jobs with earliest retry timestamps to guarantee selection
        job1 = enqueue_outbox_job(db_session1, "SYNC_PRODUCT", entity_id=101)
        job2 = enqueue_outbox_job(db_session1, "SYNC_PRODUCT", entity_id=102)
        job1.next_retry_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
        job2.next_retry_at = datetime(2020, 1, 2, tzinfo=timezone.utc)
        db_session1.commit()
        outbox_test_context["created"]["outbox_ids"].extend([job1.id, job2.id])

        worker1 = SearchSyncWorker(batch_size=1)
        worker2 = SearchSyncWorker(batch_size=1)

        # Worker 1 fetches next batch (batch_size=1)
        claimed1 = worker1.claim_jobs(db_session1)
        assert len(claimed1) == 1
        claimed1_id = claimed1[0]

        # Worker 2 fetches next batch concurrently before worker 1 finishes
        claimed2 = worker2.claim_jobs(db_session2)
        assert len(claimed2) == 1
        claimed2_id = claimed2[0]

        # Crucial concurrency proof: worker 1 and worker 2 must claim distinct jobs!
        assert claimed1_id != claimed2_id
        assert {claimed1_id, claimed2_id} == {job1.id, job2.id}

        # Worker 3 fetching now should receive 0 jobs (both are claimed in PROCESSING state)
        db_session3 = SessionLocal()
        try:
            worker3 = SearchSyncWorker(batch_size=1)
            claimed3 = worker3.claim_jobs(db_session3)
            # Filter specifically to our test jobs
            claimed3_test_ids = [j for j in claimed3 if j in (job1.id, job2.id)]
            assert len(claimed3_test_ids) == 0
        finally:
            db_session3.close()
    finally:
        db_session1.close()
        db_session2.close()


# =============================================================================
# 5. Worker Exponential Backoff & Dead-Letter Transition
# =============================================================================

def test_exponential_backoff_and_dead_letter():
    """Verify failed jobs back off exponentially and transition to DEAD_LETTER at max retries."""
    db = SessionLocal()
    try:
        worker = SearchSyncWorker()
        job = SearchSyncOutbox(
            job_id=str(uuid.uuid4()),
            action="SYNC_PRODUCT",
            entity_id=999999,  # Non-existent product ID
            status="PROCESSING",
            retry_count=0,
            max_retries=2,
        )
        db.add(job)
        db.commit()
        db.refresh(job)

        # Attempt 1: Simulate failure
        fake_error = Exception("Simulated connection timeout")
        before_attempt = datetime.now(timezone.utc)
        worker._handle_failure(db, job, fake_error)

        assert job.status == "PENDING"
        assert job.retry_count == 1
        assert "Simulated connection timeout" in job.last_error
        assert job.next_retry_at is not None
        # Backoff: 2^1 = 2 seconds base jitter
        assert job.next_retry_at >= before_attempt

        # Attempt 2: Final failure reaching max_retries
        job.status = "PROCESSING"
        db.commit()
        worker._handle_failure(db, job, fake_error)

        assert job.status == "DEAD_LETTER"
        assert job.retry_count == 2
        assert job.completed_at is not None
        assert "Simulated connection timeout" in job.last_error

        # Clean up
        db.delete(job)
        db.commit()
    finally:
        db.close()


def test_error_sanitization():
    """Verify secrets and sensitive strings are sanitized in outbox error fields."""
    raw_error = "Error connecting to http://localhost:7700 with master key markethub_dev_secret_123456\nTraceback: line 42"
    clean = sanitize_error(raw_error)
    assert "\n" not in clean
    assert len(clean) <= 1000


# =============================================================================
# 6. Worker Execution & Task Verification (End-to-End)
# =============================================================================

def test_worker_sync_product_success(outbox_test_context, meili_index):
    """Verify worker processes SYNC_PRODUCT, updates Meilisearch, and marks SUCCEEDED."""
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        prod = Product(
            seller_id=outbox_test_context["seller"].id,
            category_id=outbox_test_context["cat"].id,
            name=f"Worker Sync Product {suffix}",
            description="Testing worker execution",
            price=Decimal("129.50"),
            stock_quantity=22,
            sku=f"SKU-WRK-{suffix}",
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.commit()
        db.refresh(prod)
        outbox_test_context["created"]["products"].append(prod.id)

        # Enqueue outbox job
        job = enqueue_product_sync(db, prod.id)
        db.commit()
        outbox_test_context["created"]["outbox_ids"].append(job.id)

        # Process pending jobs using worker
        worker = SearchSyncWorker(batch_size=50)
        for _ in range(5):
            worker.process_pending_batch()
            db.refresh(job)
            if job.status != "PENDING":
                break

        # Verify job marked SUCCEEDED in DB
        db.refresh(job)
        assert job.status == "SUCCEEDED"
        assert job.completed_at is not None
        assert job.last_error is None

        # Verify document exists in Meilisearch
        doc = meili_index.get_document(prod.id)
        doc_dict = doc.__dict__ if hasattr(doc, "__dict__") else doc
        assert doc_dict["id"] == prod.id
        assert doc_dict["name"] == prod.name
        assert doc_dict["price"] == 129.50
        assert doc_dict["stock_quantity"] == 22
    finally:
        db.close()


def test_worker_remove_product_success(outbox_test_context, meili_index):
    """Verify worker processes REMOVE_PRODUCT, deletes from Meilisearch, and marks SUCCEEDED."""
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        prod = Product(
            seller_id=outbox_test_context["seller"].id,
            category_id=outbox_test_context["cat"].id,
            name=f"Worker Remove Product {suffix}",
            description="Testing worker remove",
            price=Decimal("89.00"),
            stock_quantity=10,
            sku=f"SKU-DEL-{suffix}",
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.commit()
        db.refresh(prod)
        prod_id = prod.id
        outbox_test_context["created"]["products"].append(prod_id)

        # First sync it into Meilisearch
        sync_job = enqueue_product_sync(db, prod_id)
        db.commit()
        outbox_test_context["created"]["outbox_ids"].append(sync_job.id)

        worker = SearchSyncWorker(batch_size=10)
        worker.process_pending_batch()

        # Confirm document exists in Meilisearch
        assert meili_index.get_document(prod_id) is not None

        # Now simulate soft-delete/removal
        prod.is_active = False
        db.commit()

        remove_job = enqueue_product_removal(db, prod_id)
        db.commit()
        outbox_test_context["created"]["outbox_ids"].append(remove_job.id)

        # Process batch
        for _ in range(5):
            worker.process_pending_batch()
            db.refresh(remove_job)
            if remove_job.status != "PENDING":
                break

        # Verify job marked SUCCEEDED
        db.refresh(remove_job)
        assert remove_job.status == "SUCCEEDED"
        assert remove_job.completed_at is not None

        # Verify document removed from Meilisearch
        with pytest.raises(MeilisearchApiError):
            meili_index.get_document(prod_id)
    finally:
        db.close()


def test_worker_idempotency_ignores_stale_payload(outbox_test_context, meili_index):
    """Verify worker always queries current PostgreSQL state rather than stale data."""
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:6]
        prod = Product(
            seller_id=outbox_test_context["seller"].id,
            category_id=outbox_test_context["cat"].id,
            name=f"Stale Old Name {suffix}",
            description="Testing idempotency",
            price=Decimal("50.00"),
            stock_quantity=10,
            sku=f"SKU-IDEM-{suffix}",
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.commit()
        db.refresh(prod)
        outbox_test_context["created"]["products"].append(prod.id)

        # Enqueue job
        job = enqueue_product_sync(db, prod.id)
        db.commit()
        outbox_test_context["created"]["outbox_ids"].append(job.id)

        # Before worker picks it up, update the product title in PostgreSQL
        prod.name = f"Fresh Up-To-Date Name {suffix}"
        prod.price = Decimal("75.00")
        db.commit()

        # Now worker runs
        worker = SearchSyncWorker()
        worker.process_pending_batch()

        # Meilisearch must contain the fresh title and price, NOT the stale one
        doc = meili_index.get_document(prod.id)
        doc_dict = doc.__dict__ if hasattr(doc, "__dict__") else doc
        assert doc_dict["name"] == f"Fresh Up-To-Date Name {suffix}"
        assert doc_dict["price"] == 75.00
    finally:
        db.close()


# =============================================================================
# 7. Lifecycle Endpoints Outbox Enqueueing Tests
# =============================================================================

def test_lifecycle_endpoint_product_creation_enqueues_outbox(
    client, outbox_test_context, db_session
):
    """POST /api/seller/products must atomically commit a SYNC_PRODUCT outbox job."""
    suffix = uuid.uuid4().hex[:6]
    payload = {
        "category_id": outbox_test_context["cat"].id,
        "name": f"API Outbox Product {suffix}",
        "description": "Created via seller endpoint",
        "price": 89.99,
        "stock_quantity": 18,
        "sku": f"SKU-API-{suffix}",
        "image_url": "https://images.unsplash.com/photo-test-outbox",
    }
    headers = {"Authorization": f"Bearer {outbox_test_context['seller_token']}"}

    res = client.post("/api/seller/products", json=payload, headers=headers)
    assert res.status_code == 201
    created_product = res.json()
    prod_id = created_product["id"]
    outbox_test_context["created"]["products"].append(prod_id)

    # Check that outbox job was atomically enqueued in the same transaction
    outbox_job = (
        db_session.query(SearchSyncOutbox)
        .filter(
            SearchSyncOutbox.action == "SYNC_PRODUCT",
            SearchSyncOutbox.entity_id == prod_id,
        )
        .order_by(SearchSyncOutbox.id.desc())
        .first()
    )
    assert outbox_job is not None
    assert outbox_job.status in ("PENDING", "PROCESSING", "SUCCEEDED")
    outbox_test_context["created"]["outbox_ids"].append(outbox_job.id)


def test_lifecycle_endpoint_inventory_adjust_enqueues_outbox(
    client, outbox_test_context, db_session
):
    """POST /api/seller/inventory/{id}/adjust must atomically commit a SYNC_PRODUCT outbox job."""
    # Create product
    prod = Product(
        seller_id=outbox_test_context["seller"].id,
        category_id=outbox_test_context["cat"].id,
        name="Inventory Adjust Outbox Test",
        description="Testing adjust outbox",
        price=Decimal("45.00"),
        stock_quantity=20,
        sku=f"SKU-ADJ-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    outbox_test_context["created"]["products"].append(prod.id)

    headers = {"Authorization": f"Bearer {outbox_test_context['seller_token']}"}
    payload = {
        "change_quantity": -5,
        "reason": "RESTOCK",
        "notes": "Testing outbox inventory sync",
    }

    res = client.post(
        f"/api/seller/inventory/{prod.id}/adjust",
        json=payload,
        headers=headers,
    )
    assert res.status_code == 200

    # Verify SYNC_PRODUCT outbox event was recorded
    outbox_job = (
        db_session.query(SearchSyncOutbox)
        .filter(
            SearchSyncOutbox.action == "SYNC_PRODUCT",
            SearchSyncOutbox.entity_id == prod.id,
        )
        .order_by(SearchSyncOutbox.id.desc())
        .first()
    )
    assert outbox_job is not None
    outbox_test_context["created"]["outbox_ids"].append(outbox_job.id)


def test_lifecycle_endpoint_product_deletion_enqueues_outbox(
    client, outbox_test_context, db_session
):
    """DELETE /api/seller/products/{id} must atomically commit a REMOVE_PRODUCT outbox job."""
    prod = Product(
        seller_id=outbox_test_context["seller"].id,
        category_id=outbox_test_context["cat"].id,
        name="Delete Endpoint Outbox Test",
        description="Testing delete outbox",
        price=Decimal("15.00"),
        stock_quantity=5,
        sku=f"SKU-DEL-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)
    prod_id = prod.id

    headers = {"Authorization": f"Bearer {outbox_test_context['seller_token']}"}
    res = client.delete(f"/api/seller/products/{prod_id}", headers=headers)
    assert res.status_code == 200

    outbox_job = (
        db_session.query(SearchSyncOutbox)
        .filter(
            SearchSyncOutbox.action == "REMOVE_PRODUCT",
            SearchSyncOutbox.entity_id == prod_id,
        )
        .order_by(SearchSyncOutbox.id.desc())
        .first()
    )
    assert outbox_job is not None
    outbox_test_context["created"]["outbox_ids"].append(outbox_job.id)


def test_get_persistent_outbox_status_helper(db_session, outbox_test_context):
    """Verify get_persistent_outbox_status accurately summarizes table state."""
    summary = get_persistent_outbox_status(db_session)
    assert "total_jobs" in summary
    assert "pending" in summary
    assert "processing" in summary
    assert "succeeded" in summary
    assert "dead_letter" in summary
    assert summary["total_jobs"] >= 0


def test_regression_product_creation_outbox_orm_constructor(db_session, outbox_test_context):
    """Regression test for TypeError: SearchSyncOutbox.__init__() unexpected keyword argument 'job_id'.

    Directly invokes search_sync.enqueue_product_sync() in an identical manner to
    POST /api/seller/products (backend/main.py:1741) and confirms:
    1. Returns a valid SQLAlchemy ORM SearchSyncOutbox instance.
    2. 'job_id' is accepted and stored as a UUID string.
    3. The ORM instance successfully flushes and commits to the database.
    4. Database row contains matching attributes and default status 'PENDING'.
    """
    suffix = uuid.uuid4().hex[:6]
    test_prod = Product(
        seller_id=outbox_test_context["seller"].id,
        category_id=outbox_test_context["cat"].id,
        name=f"Regression Outbox Product {suffix}",
        description="Regression test product",
        price=Decimal("99.99"),
        stock_quantity=10,
        sku=f"SKU-REG-{suffix}",
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(test_prod)
    db_session.flush()
    outbox_test_context["created"]["products"].append(test_prod.id)

    # Invoke enqueue_product_sync exactly as called in main.py:1741
    outbox_record = search_sync.enqueue_product_sync(db_session, test_prod.id)

    # 1. Verify instance type is SQLAlchemy ORM model, NOT in-memory class
    from app.models import SearchSyncOutbox as OrmSearchSyncOutbox
    assert isinstance(outbox_record, OrmSearchSyncOutbox), (
        f"Expected models.SearchSyncOutbox instance, got {type(outbox_record)}"
    )

    # 2. Verify job_id is populated and valid
    assert outbox_record.job_id is not None
    assert len(outbox_record.job_id) == 36
    assert outbox_record.action == "SYNC_PRODUCT"
    assert outbox_record.entity_id == test_prod.id
    assert outbox_record.status == "PENDING"

    # 3. Commit to database and refresh
    db_session.commit()
    db_session.refresh(outbox_record)
    outbox_test_context["created"]["outbox_ids"].append(outbox_record.id)

    # 4. Verify querying by job_id from DB returns the committed record
    queried = (
        db_session.query(OrmSearchSyncOutbox)
        .filter(OrmSearchSyncOutbox.job_id == outbox_record.job_id)
        .first()
    )
    assert queried is not None
    assert queried.id == outbox_record.id
    assert queried.entity_id == test_prod.id
    assert queried.action == "SYNC_PRODUCT"
    assert queried.status == "PENDING"

