"""Meilisearch Outbox Resilience, Failure, and Recovery Test Suite for MarketHub.

Covers:
1. Database transaction independence: Meilisearch unavailability never aborts DB transactions.
2. Outbox retry with exponential backoff on transient errors.
3. Dead-letter queue transition when max_retries is reached.
4. Crash safety: Automatic recovery of abandoned/stale PROCESSING jobs on worker restart.
5. Idempotent entity rebuilding from database source of truth.
6. Successful synchronization when Meilisearch connectivity recovers.
"""

import time
import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from meilisearch.errors import MeilisearchCommunicationError, MeilisearchApiError

from app.db.session import Base
from app.models.user import User, SellerApplication
from app.models.product import Category, Product, ProductVariant, SearchSyncOutbox
from app.search.search_sync import (
    enqueue_product_sync,
    enqueue_product_removal,
    enqueue_seller_sync,
    enqueue_reconciliation,
    get_persistent_outbox_status,
)
from app.workers.search_sync_worker import SearchSyncWorker, sanitize_error


@pytest.fixture(scope="module")
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def db(db_engine):
    Session = sessionmaker(bind=db_engine, expire_on_commit=False)
    session = Session()
    yield session
    session.close()


@pytest.fixture
def sample_merchant_and_product(db):
    seller = User(
        email=f"outbox_merchant_{uuid.uuid4().hex[:6]}@example.com",
        name="Outbox Merchant",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller)
    db.commit()

    seller_app = SellerApplication(
        user_id=seller.id,
        shop_name="Outbox Boutique",
        status="APPROVED",
    )
    uid = uuid.uuid4().hex[:6]
    cat = Category(
        name=f"Resilience Category {uid}",
        slug=f"resilience-{uid}",
    )
    db.add_all([seller_app, cat])
    db.commit()

    prod = Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Resilience Test Product",
        price=Decimal("499.00"),
        stock_quantity=10,
        sku=f"RESIL-{uuid.uuid4().hex[:6]}",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()

    return {"seller": seller, "category": cat, "product": prod}


def test_db_transaction_commits_even_if_meili_fails(db, sample_merchant_and_product):
    """Meilisearch downtime never blocks or rolls back database transactions."""
    prod = sample_merchant_and_product["product"]

    # Mutation with outbox enqueue
    prod.price = Decimal("599.00")
    job = enqueue_product_sync(db, prod.id)
    db.commit()

    # DB committed successfully
    db.refresh(prod)
    assert prod.price == Decimal("599.00")

    # Outbox job is recorded in DB as PENDING
    saved_job = db.query(SearchSyncOutbox).filter(SearchSyncOutbox.id == job.id).first()
    assert saved_job is not None
    assert saved_job.status == "PENDING"
    assert saved_job.action == "SYNC_PRODUCT"
    assert saved_job.entity_id == prod.id
    assert saved_job.retry_count == 0


def test_worker_retries_on_meilisearch_communication_error(db, sample_merchant_and_product):
    """When Meilisearch is unreachable, worker catches error, increments retry count, and backs off."""
    prod = sample_merchant_and_product["product"]
    job = enqueue_product_sync(db, prod.id)
    db.commit()

    worker = SearchSyncWorker(db_factory=lambda: db)

    # Mock Meilisearch to simulate service outage / network drop
    with patch("app.workers.search_sync_worker.get_products_index") as mock_get_index:
        mock_get_index.side_effect = MeilisearchCommunicationError("Connection refused to http://127.0.0.1:7700")

        # Claim batch
        claimed = worker.claim_jobs(db)
        assert job.id in claimed

        # Process job
        success = worker.process_job(db, job.id)
        assert success is False

        # Verify job state in DB
        db.refresh(job)
        assert job.status == "PENDING"
        assert job.retry_count == 1
        assert "Connection refused" in job.last_error
        assert job.next_retry_at is not None


def test_worker_dead_letter_queue_on_max_retries(db, sample_merchant_and_product):
    """Persistent failures transition job to DEAD_LETTER after max_retries."""
    prod = sample_merchant_and_product["product"]
    job = enqueue_product_sync(db, prod.id)
    job.max_retries = 3
    job.retry_count = 2  # Already failed twice
    db.commit()

    worker = SearchSyncWorker(db_factory=lambda: db)

    with patch("app.workers.search_sync_worker.get_products_index") as mock_get_index:
        mock_get_index.side_effect = MeilisearchCommunicationError("Unprocessable entity error from Meilisearch")

        # Claim and process final attempt
        job.status = "PROCESSING"
        job.locked_at = datetime.now(timezone.utc)
        db.commit()

        success = worker.process_job(db, job.id)
        assert success is False

        db.refresh(job)
        assert job.status == "DEAD_LETTER"
        assert job.retry_count == 3
        assert job.completed_at is not None
        assert "Unprocessable entity" in job.last_error


def test_worker_recovers_abandoned_jobs_after_crash(db, sample_merchant_and_product):
    """Worker automatically recovers stale/abandoned PROCESSING jobs left by crashed workers."""
    prod = sample_merchant_and_product["product"]
    job = enqueue_product_sync(db, prod.id)
    # Simulate crashed worker: job left in PROCESSING with locked_at from 15 minutes ago
    job.status = "PROCESSING"
    job.locked_at = datetime.now(timezone.utc) - timedelta(minutes=15)
    db.commit()

    worker = SearchSyncWorker(stale_timeout_minutes=5, db_factory=lambda: db)

    # Worker starts up and recovers abandoned jobs
    recovered_count = worker.recover_abandoned_jobs(db)
    assert recovered_count >= 1

    db.refresh(job)
    assert job.status == "PENDING"
    assert job.locked_at is None


def test_worker_success_when_meilisearch_healthy(db, sample_merchant_and_product):
    """When Meilisearch returns task completion, worker marks job SUCCEEDED."""
    prod = sample_merchant_and_product["product"]
    job = enqueue_product_sync(db, prod.id)
    db.commit()

    worker = SearchSyncWorker(db_factory=lambda: db)

    # Mock Meilisearch healthy task response
    mock_index = MagicMock()
    mock_task = MagicMock(task_uid=123)
    mock_index.add_documents.return_value = mock_task

    mock_client = MagicMock()
    mock_client.wait_for_task.return_value = MagicMock(status="succeeded")

    with patch("app.workers.search_sync_worker.get_products_index", return_value=mock_index), \
         patch("app.workers.search_sync_worker.get_meilisearch_client", return_value=mock_client):

        claimed = worker.claim_jobs(db)
        assert job.id in claimed

        success = worker.process_job(db, job.id)
        assert success is True

        db.refresh(job)
        assert job.status == "SUCCEEDED"
        assert job.completed_at is not None
        assert job.last_error is None


def test_idempotent_rebuilding_of_latest_db_state(db, sample_merchant_and_product):
    """Outbox worker always indexes latest PostgreSQL entity state, ignoring stale enqueued states."""
    prod = sample_merchant_and_product["product"]

    # Initial enqueue
    job = enqueue_product_sync(db, prod.id)
    db.commit()

    # Seller updates product again before worker processes job
    prod.name = "Updated Brand Name"
    prod.price = Decimal("888.00")
    db.commit()

    worker = SearchSyncWorker(db_factory=lambda: db)

    indexed_documents = []

    def mock_add_documents(docs, primary_key=None):
        indexed_documents.extend(docs)
        return MagicMock(task_uid=999)

    mock_index = MagicMock()
    mock_index.add_documents.side_effect = mock_add_documents

    mock_client = MagicMock()
    mock_client.wait_for_task.return_value = MagicMock(status="succeeded")

    with patch("app.workers.search_sync_worker.get_products_index", return_value=mock_index), \
         patch("app.workers.search_sync_worker.get_meilisearch_client", return_value=mock_client):

        claimed = worker.claim_jobs(db)
        success = worker.process_job(db, job.id)
        assert success is True
        assert len(indexed_documents) == 1
        assert indexed_documents[0]["name"] == "Updated Brand Name"
        assert indexed_documents[0]["price"] == 888.00
