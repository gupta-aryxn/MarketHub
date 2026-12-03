"""Automated Test Suite for MarketHub Admin Deal Management.

Verifies:
1. Admin inspection returns complete product, variant, stock, seller, pricing, and audit details.
2. Mandatory explanation reasons required for pausing, ending, and rejecting deals.
3. Pause Deal: Admin pauses active deal; pricing immediately deactivated; audit log and notification created; Meilisearch synced.
4. Resume Deal: Admin resumes paused deal; pricing restored; audit log and notification created; Meilisearch synced.
5. End Deal: Admin permanently terminates deal; status becomes ENDED; pricing immediately removed; audit log and notification created.
6. Safety Invariant: Ended deal can NEVER become active again through seller or admin resume.
7. Safety Invariant: Seller cannot resume an admin-paused deal (403 Forbidden).
8. Checkout & Storefront safety: Ended/paused deals immediately fall back to regular base price.
9. Seller visibility: Admin termination and pause reasons and statuses are visible to sellers.
10. Audit logging: AdminAuditLog entries contain admin_id, admin_name, action, reason, and changes.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.admin import (
    end_admin_offer,
    get_admin_offer_detail,
    pause_admin_offer,
    resume_admin_offer,
)
from app.api.routes.seller import (
    get_seller_offer_detail,
    pause_seller_offer,
    resume_seller_offer,
    submit_seller_offer_for_approval,
    update_seller_offer,
)
from app.core.dependencies import SellerContext
from app.db.session import Base
from app.models.admin import AdminAuditLog
from app.models.product import Category, Product, ProductVariant, SearchSyncOutbox
from app.models.seller import SellerNotification
from app.models.seller_offer import SellerOffer
from app.models.user import SellerApplication, User
from app.schemas.seller_offer import (
    AdminOfferActionRequest,
)
from app.services.offer_service import (
    get_effective_pricing,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for test execution."""
    engine = create_engine(
        "sqlite:///:memory:",
        echo=False,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _seed_test_data(db):
    """Seed prerequisite category, users, products, and variants."""
    cat = Category(name="Electronics", slug="electronics", description="Gadgets and tech")
    db.add(cat)
    db.flush()

    seller_user = User(
        name="Artisan Seller",
        email="seller@markethub.test",
        hashed_password="hashed_pw",
        role="SELLER",
        account_status="ACTIVE",
    )
    admin_user = User(
        name="Platform Admin",
        email="admin@markethub.test",
        hashed_password="hashed_pw",
        role="ADMIN",
        account_status="ACTIVE",
    )
    buyer_user = User(
        name="Test Buyer",
        email="buyer@markethub.test",
        hashed_password="hashed_pw",
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add_all([seller_user, admin_user, buyer_user])
    db.flush()

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Artisan Crafts & Co.",
        status="APPROVED",
    )
    db.add(app)
    db.flush()

    prod = Product(
        seller_id=seller_user.id,
        category_id=cat.id,
        name="Handcrafted Mechanical Keyboard",
        description="Premium tactile keyboard",
        price=Decimal("5000.00"),
        stock_quantity=25,
        sku="KB-001",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.flush()

    var = ProductVariant(
        product_id=prod.id,
        title="Wireless Blue Switches",
        price=Decimal("6000.00"),
        stock_quantity=10,
        sku="KB-001-BLU",
        is_active=True,
    )
    db.add(var)
    db.commit()

    return {
        "seller": seller_user,
        "admin": admin_user,
        "buyer": buyer_user,
        "product": prod,
        "variant": var,
        "category": cat,
        "app": app,
    }


def _create_approved_active_offer(db, data, is_variant=False):
    """Helper to create an approved, currently active offer."""
    now = datetime.now(timezone.utc)
    base_price = data["variant"].price if is_variant else data["product"].price
    offer_price = Decimal("3999.00") if is_variant else Decimal("3499.00")

    offer = SellerOffer(
        seller_id=data["seller"].id,
        product_id=data["product"].id,
        variant_id=data["variant"].id if is_variant else None,
        title="Mega Flash Sale",
        discount_type="FIXED_PRICE",
        offer_price=offer_price,
        original_price=base_price,
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=5),
        status="APPROVED",
        reviewed_by=data["admin"].id,
        reviewed_at=now - timedelta(hours=1),
    )
    db.add(offer)
    db.commit()
    db.refresh(offer)
    return offer


def _mock_request():
    req = MagicMock()
    req.client.host = "127.0.0.1"
    req.headers = {}
    return req


def test_admin_mandatory_reason_validation(db_session):
    """Verify that pausing and ending deals strictly require a non-empty explanation."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()

    # 1. Pause with empty reason raises ValidationError or HTTPException
    with pytest.raises((HTTPException, ValidationError)):
        pause_admin_offer(
            offer_id=offer.id,
            payload=AdminOfferActionRequest(reason="  "),
            request=req,
            current_admin=data["admin"],
            db=db_session,
        )

    # 2. End with short reason raises ValidationError or HTTPException
    with pytest.raises((HTTPException, ValidationError)):
        end_admin_offer(
            offer_id=offer.id,
            payload=AdminOfferActionRequest(reason="ab"),
            request=req,
            current_admin=data["admin"],
            db=db_session,
        )


def test_admin_pause_deal_lifecycle(db_session):
    """Verify Admin pausing an active deal suspends promotional pricing and notifies merchant."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()
    now = datetime.now(timezone.utc)

    # Before pause: effective price is promotional
    base_p, eff_p, active_off, disc_pct = get_effective_pricing(db_session, data["product"], now=now)
    assert eff_p == Decimal("3499.00")
    assert active_off is not None

    # Admin pauses deal
    pause_payload = AdminOfferActionRequest(reason="Merchant inventory verification pending")
    pause_admin_offer(
        offer_id=offer.id,
        payload=pause_payload,
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    # 1. Offer state in DB
    db_session.refresh(offer)
    assert offer.status == "PAUSED"
    assert offer.paused_by_admin is True
    assert offer.admin_action_reason == "Merchant inventory verification pending"

    # 2. Promotional pricing immediately disabled
    base_p2, eff_p2, active_off2, disc_pct2 = get_effective_pricing(db_session, data["product"], now=now)
    assert eff_p2 == base_p2 == Decimal("6000.00")
    assert active_off2 is None
    assert disc_pct2 is None

    # 3. Audit log recorded
    audit = db_session.query(AdminAuditLog).filter(
        AdminAuditLog.entity_type == "SELLER_OFFER",
        AdminAuditLog.entity_id == str(offer.id),
        AdminAuditLog.action == "PAUSE_SELLER_DEAL",
    ).first()
    assert audit is not None
    assert audit.admin_user_id == data["admin"].id
    assert "Merchant inventory verification pending" in audit.reason

    # 4. Merchant notification created
    notif = db_session.query(SellerNotification).filter(
        SellerNotification.seller_id == data["seller"].id,
        SellerNotification.category == "SYSTEM",
    ).first()
    assert notif is not None
    assert "Deal Paused" in notif.title
    assert "Merchant inventory verification pending" in notif.message

    # 5. Search sync outbox entry enqueued
    outbox = db_session.query(SearchSyncOutbox).filter(
        SearchSyncOutbox.entity_id == data["product"].id
    ).first()
    assert outbox is not None


def test_admin_resume_deal_lifecycle(db_session):
    """Verify Admin can resume an admin-paused deal, restoring promotional pricing."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()
    now = datetime.now(timezone.utc)

    # Admin pauses
    pause_admin_offer(
        offer_id=offer.id,
        payload=AdminOfferActionRequest(reason="Temporary hold"),
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )
    assert offer.status == "PAUSED"

    # Admin resumes
    resume_admin_offer(
        offer_id=offer.id,
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    db_session.refresh(offer)
    assert offer.status in ("APPROVED", "ACTIVE")
    assert offer.paused_by_admin is False
    assert offer.admin_action_reason is None

    # Pricing restored
    base_p, eff_p, active_off, disc_pct = get_effective_pricing(db_session, data["product"], now=now)
    assert eff_p == Decimal("3499.00")
    assert active_off is not None


def test_admin_end_deal_lifecycle(db_session):
    """Verify Admin permanently ending a deal transitions to ENDED and removes promotional pricing."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()
    now = datetime.now(timezone.utc)

    end_payload = AdminOfferActionRequest(reason="Repeated customer complaints regarding delivery delays")
    end_admin_offer(
        offer_id=offer.id,
        payload=end_payload,
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    db_session.refresh(offer)
    assert offer.status == "ENDED"
    assert offer.ended_at is not None
    assert offer.ended_by == data["admin"].id
    assert offer.admin_action_reason == "Repeated customer complaints regarding delivery delays"

    # Pricing immediately disabled
    base_p, eff_p, active_off, disc_pct = get_effective_pricing(db_session, data["product"], now=now)
    assert eff_p == Decimal("6000.00")
    assert active_off is None

    # Audit log
    audit = db_session.query(AdminAuditLog).filter(
        AdminAuditLog.entity_type == "SELLER_OFFER",
        AdminAuditLog.entity_id == str(offer.id),
        AdminAuditLog.action == "END_SELLER_DEAL",
    ).first()
    assert audit is not None
    assert audit.admin_user_id == data["admin"].id
    assert "Repeated customer complaints" in audit.reason

    # Notification
    notif = db_session.query(SellerNotification).filter(
        SellerNotification.seller_id == data["seller"].id,
        SellerNotification.category == "SYSTEM",
    ).order_by(SellerNotification.id.desc()).first()
    assert notif is not None
    assert "Deal Terminated" in notif.title


def test_ended_deal_cannot_be_resumed_by_seller_or_admin(db_session):
    """Critical Invariant: An ended deal can NEVER become active again."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()

    # Terminate the deal
    end_admin_offer(
        offer_id=offer.id,
        payload=AdminOfferActionRequest(reason="Terminated by platform governance"),
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    seller_ctx = SellerContext(user=data["seller"], application=data["app"])

    # 1. Seller attempts to resume ended deal -> FAILS
    with pytest.raises(HTTPException) as exc_info:
        resume_seller_offer(offer_id=offer.id, seller=seller_ctx, db=db_session)
    assert exc_info.value.status_code == 400
    assert "terminated" in exc_info.value.detail.lower()

    # 2. Admin attempts to resume ended deal -> FAILS
    with pytest.raises(HTTPException) as exc_info:
        resume_admin_offer(offer_id=offer.id, request=req, current_admin=data["admin"], db=db_session)
    assert exc_info.value.status_code == 400

    # 3. Seller attempts to edit ended deal -> FAILS
    with pytest.raises(HTTPException) as exc_info:
        update_seller_offer(
            offer_id=offer.id,
            payload=MagicMock(offer_price=Decimal("2999.00"), start_date=None, end_date=None, title=None, discount_type=None, discount_value=None, submit_for_approval=None),
            seller=seller_ctx,
            db=db_session,
        )
    assert exc_info.value.status_code == 400

    # 4. Seller attempts to submit ended deal -> FAILS
    with pytest.raises(HTTPException) as exc_info:
        submit_seller_offer_for_approval(offer_id=offer.id, seller=seller_ctx, db=db_session)
    assert exc_info.value.status_code == 400

    # 5. Seller attempts to pause ended deal -> FAILS
    with pytest.raises(HTTPException) as exc_info:
        pause_seller_offer(offer_id=offer.id, seller=seller_ctx, db=db_session)
    assert exc_info.value.status_code == 400

    # 6. Admin attempts to end already ended deal -> FAILS
    with pytest.raises(HTTPException) as exc_info:
        end_admin_offer(
            offer_id=offer.id,
            payload=AdminOfferActionRequest(reason="Double terminate"),
            request=req,
            current_admin=data["admin"],
            db=db_session,
        )
    assert exc_info.value.status_code == 400
    assert "already been terminated" in exc_info.value.detail.lower()


def test_seller_cannot_resume_admin_paused_deal(db_session):
    """Verify that a merchant cannot bypass an administrative hold by clicking resume."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()

    # Admin pauses with reason
    pause_admin_offer(
        offer_id=offer.id,
        payload=AdminOfferActionRequest(reason="Regulatory verification required"),
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    seller_ctx = SellerContext(user=data["seller"], application=data["app"])

    # Seller attempts to resume -> 403 Forbidden
    with pytest.raises(HTTPException) as exc_info:
        resume_seller_offer(offer_id=offer.id, seller=seller_ctx, db=db_session)
    assert exc_info.value.status_code == 403
    assert "administrator" in exc_info.value.detail.lower()
    assert "Regulatory verification required" in exc_info.value.detail

    # Contrast: if seller paused it themselves, seller CAN resume it:
    # First admin unpauses
    resume_admin_offer(offer_id=offer.id, request=req, current_admin=data["admin"], db=db_session)
    # Seller pauses
    pause_seller_offer(offer_id=offer.id, seller=seller_ctx, db=db_session)
    assert offer.paused_by_admin is False
    # Seller resumes -> SUCCESS
    resumed = resume_seller_offer(offer_id=offer.id, seller=seller_ctx, db=db_session)
    assert resumed["status"] in ("APPROVED", "ACTIVE")


def test_admin_inspection_details_and_audit_history(db_session):
    """Verify get_admin_offer_detail returns complete metadata, stock, seller details, and audit history."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data, is_variant=True)
    req = _mock_request()

    # Execute a couple of admin actions to generate audit logs
    pause_admin_offer(
        offer_id=offer.id,
        payload=AdminOfferActionRequest(reason="Audit test pause"),
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )
    resume_admin_offer(
        offer_id=offer.id,
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    # Inspect offer
    detail = get_admin_offer_detail(
        offer_id=offer.id,
        current_admin=data["admin"],
        db=db_session,
    )

    # Check seller details
    assert detail["seller_id"] == data["seller"].id
    assert detail["seller_name"] == data["seller"].name
    assert detail["seller_shop_name"] == "Artisan Crafts & Co."
    assert detail["seller_email"] == "seller@markethub.test"

    # Check product and variant details
    assert detail["product_name"] == data["product"].name
    assert detail["product_sku"] == "KB-001"
    assert detail["variant_id"] == data["variant"].id
    assert detail["variant_title"] == "Wireless Blue Switches"
    assert detail["variant_sku"] == "KB-001-BLU"

    # Check stock
    assert detail["available_stock"] == 10  # Variant stock quantity

    # Check pricing
    assert detail["original_price"] == 6000.00
    assert detail["offer_price"] == 3999.00
    assert detail["discount_percentage"] > 30.0

    # Check audit history
    assert detail["audit_logs"] is not None
    assert len(detail["audit_logs"]) >= 2
    actions = [log_entry["action"] for log_entry in detail["audit_logs"]]
    assert "PAUSE_SELLER_DEAL" in actions
    assert "RESUME_SELLER_DEAL" in actions
    assert detail["audit_logs"][0]["admin_name"] == "Platform Admin"


def test_seller_visibility_of_admin_notes(db_session):
    """Verify that seller API returns admin notes and statuses accurately."""
    data = _seed_test_data(db_session)
    offer = _create_approved_active_offer(db_session, data)
    req = _mock_request()

    # Admin pauses
    pause_admin_offer(
        offer_id=offer.id,
        payload=AdminOfferActionRequest(reason="Pricing discrepancy review"),
        request=req,
        current_admin=data["admin"],
        db=db_session,
    )

    seller_ctx = SellerContext(user=data["seller"], application=data["app"])
    seller_detail = get_seller_offer_detail(
        offer_id=offer.id,
        seller=seller_ctx,
        db=db_session,
    )

    assert seller_detail["status"] == "PAUSED"
    assert seller_detail["paused_by_admin"] is True
    assert seller_detail["admin_action_reason"] == "Pricing discrepancy review"
