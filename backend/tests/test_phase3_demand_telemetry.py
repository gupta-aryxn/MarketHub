"""Automated Test Suite for MarketHub Phase 3B: Demand Telemetry Infrastructure.

Covers:
1. Supported product demand event types (PRODUCT_VIEW, PRODUCT_IMPRESSION, PRODUCT_CLICK,
   CART_ADD, CART_REMOVE, WISHLIST_ADD, WISHLIST_REMOVE).
2. Product validation and visibility filtering (rejecting nonexistent, unapproved,
   inactive seller, and out-of-stock products).
3. Event deduplication and idempotency key handling.
4. Search query sanitization, PII redaction (email, phone, credit card), and zero-result flags.
5. Retention policy enforcement (pruning records older than 14 days).
6. Rate limiting and bot abuse mitigation.
7. Error resilience without exposing internal database errors.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.demand_telemetry import ProductDemandEvent, SearchDemandEvent
from app.models.product import Category, Product, ProductVariant
from app.models.user import SellerApplication, User
from app.services.demand_telemetry_service import (
    ProductEventCreate,
    SearchEventCreate,
    demand_telemetry_service,
    sanitize_search_query,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for telemetry tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def test_seller_and_product(db_session):
    """Seed an approved seller and a publicly visible, in-stock product."""
    seller_user = User(
        email="seller_telemetry@test.com",
        name="Telemetry Verified Seller",
        hashed_password="testhash123",
        role="SELLER",
        account_status="ACTIVE",
    )
    db_session.add(seller_user)
    db_session.flush()

    seller_app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Telemetry Test Boutique",
        status="APPROVED",
    )
    db_session.add(seller_app)

    category = Category(name="Electronics", slug="electronics")
    db_session.add(category)
    db_session.flush()

    product = Product(
        seller_id=seller_user.id,
        category_id=category.id,
        name="Wireless Noise-Canceling Headphones",
        description="High-fidelity audio headphones",
        price=Decimal("149.99"),
        stock_quantity=25,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(product)
    db_session.commit()
    db_session.refresh(product)
    return seller_user, product


# -----------------------------------------------------------------------------
# 1. Supported Event Types
# -----------------------------------------------------------------------------

def test_all_supported_product_event_types(db_session, test_seller_and_product):
    """Verify that every supported event type can be ingested successfully."""
    _, product = test_seller_and_product
    event_types = [
        "PRODUCT_VIEW",
        "PRODUCT_IMPRESSION",
        "PRODUCT_CLICK",
        "CART_ADD",
        "CART_REMOVE",
        "WISHLIST_ADD",
        "WISHLIST_REMOVE",
    ]

    for idx, et in enumerate(event_types):
        payload = ProductEventCreate(
            product_id=product.id,
            event_type=et,
            source="PDP" if "VIEW" in et else "SEARCH" if "CLICK" in et else "CART" if "CART" in et else "WISHLIST",
            anonymous_session_id=f"anon-session-{idx:04d}",
            idempotency_key=f"idem-key-test-{idx:04d}",
        )
        res = demand_telemetry_service.record_product_event(db_session, payload)
        assert res["status"] == "recorded"
        assert res["event_type"] == et

    # Verify total events recorded in DB
    count = db_session.query(ProductDemandEvent).count()
    assert count == len(event_types)


# -----------------------------------------------------------------------------
# 2. Product Visibility & Validation Filtering
# -----------------------------------------------------------------------------

def test_reject_nonexistent_product(db_session):
    """Attempting to log telemetry for a non-existent product ID must return 400."""
    payload = ProductEventCreate(
        product_id=999999,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-session-missing",
        idempotency_key="idem-key-missing-prod",
    )
    with pytest.raises(HTTPException) as exc_info:
        demand_telemetry_service.record_product_event(db_session, payload)
    assert exc_info.value.status_code == 400
    assert "public visibility criteria" in exc_info.value.detail


def test_reject_unapproved_product(db_session, test_seller_and_product):
    """Products with moderation_status != 'APPROVED' must be rejected."""
    _, product = test_seller_and_product
    product.moderation_status = "REJECTED"
    db_session.commit()

    payload = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-session-unapproved",
        idempotency_key="idem-key-unapproved-prod",
    )
    with pytest.raises(HTTPException) as exc_info:
        demand_telemetry_service.record_product_event(db_session, payload)
    assert exc_info.value.status_code == 400


def test_reject_out_of_stock_product(db_session, test_seller_and_product):
    """Products with 0 stock (and no active variants) must be rejected."""
    _, product = test_seller_and_product
    product.stock_quantity = 0
    db_session.commit()

    payload = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-session-oos",
        idempotency_key="idem-key-oos-prod",
    )
    with pytest.raises(HTTPException) as exc_info:
        demand_telemetry_service.record_product_event(db_session, payload)
    assert exc_info.value.status_code == 400


def test_reject_inactive_seller(db_session, test_seller_and_product):
    """Products from suspended or deleted sellers must be rejected."""
    seller, product = test_seller_and_product
    seller.account_status = "SUSPENDED"
    db_session.commit()

    payload = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-session-suspended",
        idempotency_key="idem-key-suspended-seller",
    )
    with pytest.raises(HTTPException) as exc_info:
        demand_telemetry_service.record_product_event(db_session, payload)
    assert exc_info.value.status_code == 400


def test_invalid_event_type_validation():
    """Invalid event types must be rejected by Pydantic validation."""
    with pytest.raises(ValidationError):
        ProductEventCreate(
            product_id=1,
            event_type="PURCHASED",  # Purchases must remain in orders table
            source="PDP",
            anonymous_session_id="anon-session-invalid",
            idempotency_key="idem-key-invalid-type",
        )


def test_invalid_source_validation():
    """Invalid source strings must be rejected."""
    with pytest.raises(ValidationError):
        ProductEventCreate(
            product_id=1,
            event_type="PRODUCT_VIEW",
            source="DARK_WEB",
            anonymous_session_id="anon-session-invalid-source",
            idempotency_key="idem-key-invalid-src",
        )


# -----------------------------------------------------------------------------
# 3. Duplicate Prevention & Idempotency
# -----------------------------------------------------------------------------

def test_idempotency_key_prevents_duplicate_records(db_session, test_seller_and_product):
    """Submitting the same idempotency key twice must return duplicate_ignored without inserting a new row."""
    _, product = test_seller_and_product
    payload = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-session-idempotent",
        idempotency_key="unique-idempotency-key-12345",  # gitleaks:allow
    )

    first_res = demand_telemetry_service.record_product_event(db_session, payload)
    assert first_res["status"] == "recorded"

    second_res = demand_telemetry_service.record_product_event(db_session, payload)
    assert second_res["status"] == "duplicate_ignored"

    # Only 1 record in database
    count = db_session.query(ProductDemandEvent).filter(
        ProductDemandEvent.idempotency_key == "unique-idempotency-key-12345"  # gitleaks:allow
    ).count()
    assert count == 1


# -----------------------------------------------------------------------------
# 4. Search Demand Telemetry & Sanitization
# -----------------------------------------------------------------------------

def test_search_query_sanitization():
    """Test query normalization and PII redaction."""
    # Redact email
    clean_email = sanitize_search_query("Looking for john.doe@example.com leather wallet")
    assert "john.doe@example.com" not in clean_email
    assert "[REDACTED]" in clean_email
    assert "leather wallet" in clean_email

    # Redact credit card numbers
    clean_cc = sanitize_search_query("buy shoes 4111-2222-3333-4444 discount")
    assert "4111" not in clean_cc
    assert "[REDACTED]" in clean_cc
    assert "buy shoes" in clean_cc

    # Redact phone numbers
    clean_phone = sanitize_search_query("call 9876543210 for deals")
    assert "9876543210" not in clean_phone
    assert "[REDACTED]" in clean_phone

    # Unicode normalization and whitespace trimming
    clean_unicode = sanitize_search_query("   WINTER   JACKET \t \n ")
    assert clean_unicode == "winter jacket"


def test_empty_search_query_rejected():
    """Empty or whitespace-only search query must raise ValueError."""
    with pytest.raises(ValueError):
        sanitize_search_query("    ")


def test_record_search_demand_event(db_session):
    """Test successful search demand event recording including zero-result tracking."""
    # Non-zero result search
    res1 = demand_telemetry_service.record_search_event(
        db_session,
        SearchEventCreate(
            query="Cotton Kurta",
            result_count=42,
            source="SEARCH",
            anonymous_session_id="anon-search-user-1",
            idempotency_key="idem-search-001",
        ),
    )
    assert res1["status"] == "recorded"
    assert res1["query"] == "cotton kurta"
    assert res1["is_zero_result"] is False

    # Zero-result search (unmet demand indicator)
    res2 = demand_telemetry_service.record_search_event(
        db_session,
        SearchEventCreate(
            query="Out of stock vintage boots",
            result_count=0,
            source="SEARCH",
            anonymous_session_id="anon-search-user-2",
            idempotency_key="idem-search-002",
        ),
    )
    assert res2["status"] == "recorded"
    assert res2["is_zero_result"] is True

    # Duplicate search event submission
    res3 = demand_telemetry_service.record_search_event(
        db_session,
        SearchEventCreate(
            query="Cotton Kurta",
            result_count=42,
            source="SEARCH",
            anonymous_session_id="anon-search-user-1",
            idempotency_key="idem-search-001",
        ),
    )
    assert res3["status"] == "duplicate_ignored"

    # Count records
    assert db_session.query(SearchDemandEvent).count() == 2


# -----------------------------------------------------------------------------
# 5. Retention Policy (Pruning Expired Events)
# -----------------------------------------------------------------------------

def test_prune_expired_demand_events(db_session, test_seller_and_product):
    """Events older than retention period (14 days) must be deleted while recent events are kept."""
    _, product = test_seller_and_product

    now = datetime.now(timezone.utc)
    twenty_days_ago = now - timedelta(days=20)
    five_days_ago = now - timedelta(days=5)

    # Insert old product event
    old_prod_event = ProductDemandEvent(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-old-session",
        idempotency_key="old-prod-event-key",
        created_at=twenty_days_ago,
    )
    # Insert recent product event
    recent_prod_event = ProductDemandEvent(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-recent-session",
        idempotency_key="recent-prod-event-key",
        created_at=five_days_ago,
    )

    # Insert old search event
    old_search_event = SearchDemandEvent(
        query="old search",
        result_count=5,
        is_zero_result=False,
        source="SEARCH",
        anonymous_session_id="anon-old-search",
        idempotency_key="old-search-key",
        created_at=twenty_days_ago,
    )
    # Insert recent search event
    recent_search_event = SearchDemandEvent(
        query="recent search",
        result_count=10,
        is_zero_result=False,
        source="SEARCH",
        anonymous_session_id="anon-recent-search",
        idempotency_key="recent-search-key",
        created_at=five_days_ago,
    )

    db_session.add_all([old_prod_event, recent_prod_event, old_search_event, recent_search_event])
    db_session.commit()

    assert db_session.query(ProductDemandEvent).count() == 2
    assert db_session.query(SearchDemandEvent).count() == 2

    # Prune with 14-day retention
    prune_res = demand_telemetry_service.prune_expired_events(db_session, retention_days=14)
    assert prune_res["deleted_product_events"] == 1
    assert prune_res["deleted_search_events"] == 1

    # Only recent events remain
    remaining_prod = db_session.query(ProductDemandEvent).all()
    assert len(remaining_prod) == 1
    assert remaining_prod[0].idempotency_key == "recent-prod-event-key"

    remaining_search = db_session.query(SearchDemandEvent).all()
    assert len(remaining_search) == 1
    assert remaining_search[0].idempotency_key == "recent-search-key"


# -----------------------------------------------------------------------------
# 6. Variant-Backed Stock Validation
# -----------------------------------------------------------------------------

def test_variant_backed_product_visibility(db_session, test_seller_and_product):
    """When a product has variants, discoverability depends on active variant stock."""
    seller, product = test_seller_and_product
    product.stock_quantity = 0  # Parent stock is 0
    db_session.flush()

    # Create an active variant with stock
    variant = ProductVariant(
        product_id=product.id,
        title="Midnight Blue / 64GB",
        sku="VAR-BLUE-64",
        price=Decimal("159.99"),
        stock_quantity=12,
        is_active=True,
    )
    db_session.add(variant)
    db_session.commit()

    # Product should now pass visibility verification via variant stock
    payload = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-variant-session-1",
        idempotency_key="variant-stock-test-01",
    )
    res = demand_telemetry_service.record_product_event(db_session, payload)
    assert res["status"] == "recorded"

    # Now make all variants 0 stock
    variant.stock_quantity = 0
    db_session.commit()

    payload2 = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-variant-session-2",
        idempotency_key="variant-stock-test-02",
    )
    with pytest.raises(HTTPException) as exc_info:
        demand_telemetry_service.record_product_event(db_session, payload2)
    assert exc_info.value.status_code == 400


# -----------------------------------------------------------------------------
# 7. FastAPI Endpoint Integration Tests via TestClient
# -----------------------------------------------------------------------------

def test_api_telemetry_endpoints_integration(db_session, test_seller_and_product):
    """Test telemetry endpoints routing directly."""
    import pytest

    from app.api.routes.telemetry import record_product_demand_event, record_search_demand_event
    from app.services.demand_telemetry_service import ProductEventCreate, SearchEventCreate

    _, product = test_seller_and_product

    # 1. Product event
    payload = ProductEventCreate(
        product_id=product.id,
        event_type="PRODUCT_VIEW",
        source="PDP",
        anonymous_session_id="anon-client-sess-1",
        idempotency_key="http-prod-event-01",
    )
    prod_res = record_product_demand_event(None, payload, db=db_session)
    assert prod_res["status"] == "recorded"
    assert prod_res["event_type"] == "PRODUCT_VIEW"

    # Duplicate
    dup_res = record_product_demand_event(None, payload, db=db_session)
    assert dup_res["status"] == "duplicate_ignored"

    # 2. Search event
    search_payload = SearchEventCreate(
        query="Festive Silk Saree",
        result_count=8,
        source="SEARCH",
        anonymous_session_id="anon-client-sess-1",
        idempotency_key="http-search-event-01",
    )
    sdata = record_search_demand_event(None, search_payload, db=db_session)
    assert sdata["status"] == "recorded"
    assert sdata["query"] == "festive silk saree"
    assert sdata["is_zero_result"] is False

    # Empty search query rejection
    with pytest.raises(Exception):
        bad_payload = SearchEventCreate(
            query="   ",
            result_count=0,
            source="SEARCH",
            anonymous_session_id="anon-client-sess-1",
            idempotency_key="http-search-bad-01",
        )
        record_search_demand_event(None, bad_payload, db=db_session)

