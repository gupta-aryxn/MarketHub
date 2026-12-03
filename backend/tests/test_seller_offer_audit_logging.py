"""Dedicated Regression Test Suite for Seller Deal Creation & Offer Audit Logging.

Verifies:
1. Exact root cause fix: Seller audit logs are committed atomically and transaction-consistently.
2. Every successful offer creation creates exactly ONE SellerAuditLog with all required fields:
   - Action: CREATE_OFFER
   - Category: OFFER
   - Seller ID and authenticated actor ID
   - Offer ID (entity_id and in new_values)
   - Offer title (entity_name and in new_values)
   - Product reference (product_id, product_name) and variant reference
   - Original price and offer price
   - Discount details (discount_type, discount_value)
   - Start and end dates
   - Initial status (ACTIVE, SCHEDULED, DRAFT)
   - Timestamp (created_at)
   - Human-readable description
   - No sensitive information logged
3. Failed operations (e.g. invalid price, unowned product) roll back and NEVER produce success audit logs.
4. All offer lifecycle actions create exactly one audit log:
   - CREATE_OFFER
   - UPDATE_OFFER
   - PUBLISH_OFFER
   - PAUSE_OFFER
   - RESUME_OFFER
   - END_OFFER
   - DELETE_OFFER
5. API query & filter verification via get_seller_audit_logs:
   - ALL filter shows the offer audit logs
   - OFFER category filter shows the offer audit logs
   - Multi-tenant isolation: another seller CANNOT see these logs
   - Querying from a fresh session proves physical persistence (not uncommitted identity-map artifact)
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.seller import (
    SellerContext,
    create_seller_offer,
    delete_seller_offer,
    end_seller_offer,
    get_seller_audit_logs,
    pause_seller_offer,
    publish_seller_offer,
    resume_seller_offer,
    update_seller_offer,
)
from app.db.session import Base
from app.models.product import Category, Product, ProductVariant
from app.models.seller import SellerAuditLog
from app.models.seller_offer import SellerOffer
from app.models.user import SellerApplication, User
from app.schemas.seller_offer import SellerOfferCreate, SellerOfferUpdate


@pytest.fixture
def test_env():
    """Create isolated in-memory database with seeded seller, buyer, product, and variant."""
    engine = create_engine(
        "sqlite:///:memory:",
        echo=False,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()

    # Create seller 1
    seller_user = User(
        email="seller1@dealtest.com",
        name="Alpha Seller",
        hashed_password="hashed_pw_secret",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller_user)
    db.commit()
    db.refresh(seller_user)

    seller_app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Alpha Boutique",
        status="APPROVED",
    )
    db.add(seller_app)
    db.commit()
    db.refresh(seller_app)

    seller_ctx = SellerContext(user=seller_user, application=seller_app)

    # Create seller 2 (for isolation test)
    seller_user_2 = User(
        email="seller2@dealtest.com",
        name="Beta Seller",
        hashed_password="hashed_pw_secret_2",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller_user_2)
    db.commit()
    db.refresh(seller_user_2)

    seller_app_2 = SellerApplication(
        user_id=seller_user_2.id,
        shop_name="Beta Boutique",
        status="APPROVED",
    )
    db.add(seller_app_2)
    db.commit()
    db.refresh(seller_app_2)

    seller_ctx_2 = SellerContext(user=seller_user_2, application=seller_app_2)

    # Create Category
    cat = Category(name="Electronics", slug="electronics")
    db.add(cat)
    db.commit()
    db.refresh(cat)

    # Create Product owned by seller 1
    prod = Product(
        seller_id=seller_user.id,
        category_id=cat.id,
        name="Wireless ANC Headphones",
        description="Premium headphones with noise cancellation",
        price=Decimal("2000.00"),
        stock_quantity=50,
        is_active=True,
        sku="ANC-HEADPHONE-01",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Create Variant
    var = ProductVariant(
        product_id=prod.id,
        title="Midnight Black",
        sku="ANC-HEADPHONE-BLK",
        price=Decimal("2200.00"),
        stock_quantity=25,
        is_active=True,
    )
    db.add(var)
    db.commit()
    db.refresh(var)

    yield {
        "engine": engine,
        "Session": Session,
        "db": db,
        "seller_ctx": seller_ctx,
        "seller_ctx_2": seller_ctx_2,
        "product": prod,
        "variant": var,
    }

    db.close()
    Base.metadata.drop_all(bind=engine)


def test_create_offer_persists_transaction_consistent_audit_log(test_env):
    """Test that creating a deal creates exactly one audit log record that persists across session closure."""
    db = test_env["db"]
    seller_ctx = test_env["seller_ctx"]
    prod = test_env["product"]
    var = test_env["variant"]
    Session = test_env["Session"]

    now = datetime.now(timezone.utc)
    start_dt = now - timedelta(hours=1)
    end_dt = now + timedelta(days=5)

    payload = SellerOfferCreate(
        product_id=prod.id,
        variant_id=var.id,
        title="Midnight Black Flash Sale 25% Off",
        discount_type="PERCENTAGE",
        discount_value=25.0,
        offer_price=Decimal("1650.00"),
        start_date=start_dt.isoformat(),
        end_date=end_dt.isoformat(),
        publish=True,
        submit_for_approval=True,
    )

    # Execute endpoint
    resp = create_seller_offer(payload=payload, seller=seller_ctx, db=db)
    offer_id = resp["id"] if isinstance(resp, dict) else resp.id

    # Close the current session and open a brand new session to verify physical persistence!
    db.close()
    new_db = Session()

    # Query audit logs
    logs = (
        new_db.query(SellerAuditLog)
        .filter(
            SellerAuditLog.entity_id == offer_id,
            SellerAuditLog.action == "CREATE_OFFER",
        )
        .all()
    )

    # 1. Exactly one audit record persisted
    assert len(logs) == 1, f"Expected exactly 1 CREATE_OFFER audit log, found {len(logs)}"
    log = logs[0]

    # 2. Action & Category
    assert log.action == "CREATE_OFFER"
    assert log.category == "OFFER"

    # 3. Seller ID and authenticated actor
    assert log.seller_id == seller_ctx.seller_id
    assert log.actor_id == seller_ctx.user.id

    # 4. Entity metadata
    assert log.entity_type == "SellerOffer"
    assert log.entity_id == offer_id
    assert log.entity_name == "Midnight Black Flash Sale 25% Off"

    # 5. new_values metadata verification
    nv = log.new_values
    assert nv is not None
    assert nv["offer_id"] == offer_id
    assert nv["title"] == "Midnight Black Flash Sale 25% Off"
    assert nv["product_id"] == prod.id
    assert nv["product_name"] == prod.name
    assert nv["variant_id"] == var.id
    assert nv["variant_title"] == var.title
    assert nv["original_price"] == 2200.0  # Variant base price
    assert nv["offer_price"] == 1650.0
    assert nv["discount_type"] == "PERCENTAGE"
    assert nv["discount_value"] == 25.0
    assert nv["status"] == "ACTIVE"
    assert nv["start_date"] is not None
    assert nv["end_date"] is not None
    assert "description" in nv
    assert "Midnight Black Flash Sale 25% Off" in nv["description"]

    # 6. Status and timestamp
    assert log.status == "SUCCESS"
    assert log.created_at is not None

    # 7. No sensitive information in audit values
    for val in nv.values():
        val_str = str(val).lower()
        assert "password" not in val_str
        assert "secret" not in val_str
        assert "token" not in val_str

    new_db.close()


def test_failed_offer_creation_never_creates_audit_log(test_env):
    """Failed operations (e.g. invalid price, unowned product) must not create success audit logs."""
    db = test_env["db"]
    seller_ctx = test_env["seller_ctx"]
    prod = test_env["product"]
    Session = test_env["Session"]

    now = datetime.now(timezone.utc)
    start_dt = now + timedelta(days=1)
    end_dt = now + timedelta(days=5)

    # Attempt to create an offer with offer_price >= base_price (invalid)
    bad_payload = SellerOfferCreate(
        product_id=prod.id,
        variant_id=None,
        title="Invalid Price Deal",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("2500.00"),  # Base price is 2000.00
        start_date=start_dt.isoformat(),
        end_date=end_dt.isoformat(),
        publish=False,
    )

    with pytest.raises(HTTPException) as exc_info:
        create_seller_offer(payload=bad_payload, seller=seller_ctx, db=db)
    assert exc_info.value.status_code == 400

    # Verify NO audit logs created
    db.close()
    new_db = Session()
    count = new_db.query(SellerAuditLog).filter(SellerAuditLog.action == "CREATE_OFFER").count()
    assert count == 0
    new_db.close()


def test_all_offer_activities_audit_logging(test_env):
    """Test full offer lifecycle: create, update, publish, pause, resume, end, delete.
    Each action must create exactly one correct audit entry committed to the database.
    """
    Session = test_env["Session"]
    seller_ctx = test_env["seller_ctx"]
    prod = test_env["product"]

    db = Session()
    now = datetime.now(timezone.utc)
    start_dt = now + timedelta(days=1)
    end_dt = now + timedelta(days=10)

    # 1. Create offer (DRAFT)
    create_payload = SellerOfferCreate(
        product_id=prod.id,
        title="Lifecycle Test Deal",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("1500.00"),
        start_date=start_dt.isoformat(),
        end_date=end_dt.isoformat(),
        publish=False,
    )
    created = create_seller_offer(payload=create_payload, seller=seller_ctx, db=db)
    offer_id = created["id"] if isinstance(created, dict) else created.id
    db.close()

    # Verify CREATE_OFFER persisted in new session
    db = Session()
    create_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "CREATE_OFFER").all()
    assert len(create_logs) == 1
    assert create_logs[0].new_values["status"] == "DRAFT"

    # 2. Update offer
    update_payload = SellerOfferUpdate(
        title="Lifecycle Test Deal Updated",
        offer_price=Decimal("1400.00"),
    )
    update_seller_offer(offer_id=offer_id, payload=update_payload, seller=seller_ctx, db=db)
    db.close()

    # Verify UPDATE_OFFER persisted
    db = Session()
    update_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "UPDATE_OFFER").all()
    assert len(update_logs) == 1
    assert update_logs[0].previous_values["offer_price"] == 1500.0
    assert update_logs[0].new_values["offer_price"] == 1400.0

    # 3. Publish offer
    publish_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    db.close()

    # Verify PUBLISH_OFFER persisted
    db = Session()
    pub_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "PUBLISH_OFFER").all()
    assert len(pub_logs) == 1
    assert pub_logs[0].category == "OFFER"

    # 4. Pause offer
    pause_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    db.close()

    # Verify PAUSE_OFFER persisted
    db = Session()
    pause_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "PAUSE_OFFER").all()
    assert len(pause_logs) == 1
    assert pause_logs[0].new_values["status"] == "PAUSED"

    # 5. Resume offer
    resume_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    db.close()

    # Verify RESUME_OFFER persisted
    db = Session()
    resume_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "RESUME_OFFER").all()
    assert len(resume_logs) == 1
    assert resume_logs[0].previous_values["status"] == "PAUSED"

    # 6. End offer
    end_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    db.close()

    # Verify END_OFFER persisted
    db = Session()
    end_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "END_OFFER").all()
    assert len(end_logs) == 1
    assert end_logs[0].new_values["status"] == "ENDED"

    # Set offer to DRAFT to test delete
    off_obj = db.query(SellerOffer).filter(SellerOffer.id == offer_id).first()
    off_obj.status = "DRAFT"
    db.commit()

    # 7. Delete offer
    delete_seller_offer(offer_id=offer_id, seller=seller_ctx, db=db)
    db.close()

    # Verify DELETE_OFFER persisted
    db = Session()
    del_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id, SellerAuditLog.action == "DELETE_OFFER").all()
    assert len(del_logs) == 1
    assert del_logs[0].category == "OFFER"

    # Total audit logs for this offer entity_id must be exactly 7
    total_logs = db.query(SellerAuditLog).filter(SellerAuditLog.entity_id == offer_id).all()
    assert len(total_logs) == 7
    db.close()


def test_audit_logs_api_filtering_and_multi_tenant_isolation(test_env):
    """Test GET /api/seller/audit-logs behavior:
    - ALL filter shows the offer entry
    - OFFER category filter shows the offer entry
    - Refreshing / querying from new sessions preserves the entry
    - Another seller CANNOT see this entry (tenant isolation)
    """
    Session = test_env["Session"]
    seller_ctx = test_env["seller_ctx"]
    seller_ctx_2 = test_env["seller_ctx_2"]
    prod = test_env["product"]

    db = Session()
    now = datetime.now(timezone.utc)

    payload = SellerOfferCreate(
        product_id=prod.id,
        title="Special Deal For Audit Query",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("1499.00"),
        start_date=(now - timedelta(hours=2)).isoformat(),
        end_date=(now + timedelta(days=3)).isoformat(),
        publish=True,
    )
    created = create_seller_offer(payload=payload, seller=seller_ctx, db=db)
    offer_id = created["id"] if isinstance(created, dict) else created.id
    db.close()

    # Test 1: Query with category=None or "ALL" from a new session
    db = Session()
    all_resp = get_seller_audit_logs(
        category="ALL",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=seller_ctx,
        db=db,
    )
    matching_all = [item for item in all_resp.items if item.action == "CREATE_OFFER" and item.entity_id == str(offer_id)]
    assert len(matching_all) == 1, "ALL filter must include the CREATE_OFFER entry"
    assert matching_all[0].category == "OFFER"
    assert matching_all[0].actor_id == seller_ctx.user.id

    # Test 2: Query with category="OFFER"
    offer_resp = get_seller_audit_logs(
        category="OFFER",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=seller_ctx,
        db=db,
    )
    matching_offer = [item for item in offer_resp.items if item.action == "CREATE_OFFER" and item.entity_id == str(offer_id)]
    assert len(matching_offer) == 1, "OFFER filter must include the CREATE_OFFER entry"
    assert matching_offer[0].new_values["offer_price"] == 1499.0
    assert matching_offer[0].new_values["title"] == "Special Deal For Audit Query"

    # Test 3: Query with search parameter
    search_resp = get_seller_audit_logs(
        category=None,
        action=None,
        search="Special Deal",
        page=1,
        limit=10,
        seller=seller_ctx,
        db=db,
    )
    matching_search = [item for item in search_resp.items if item.entity_id == str(offer_id)]
    assert len(matching_search) == 1

    # Test 4: Another seller querying audit logs CANNOT see seller 1's entries
    other_resp = get_seller_audit_logs(
        category="OFFER",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=seller_ctx_2,
        db=db,
    )
    assert len(other_resp.items) == 0, "Another seller must NOT see this seller's audit logs"

    other_all_resp = get_seller_audit_logs(
        category="ALL",
        action=None,
        search=None,
        page=1,
        limit=10,
        seller=seller_ctx_2,
        db=db,
    )
    assert len(other_all_resp.items) == 0, "Another seller must NOT see this seller's audit logs in ALL filter"

    db.close()
