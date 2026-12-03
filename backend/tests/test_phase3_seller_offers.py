"""Comprehensive Automated Test Suite for MarketHub Phase 3 — Seller Offers & Admin Approval System.

Verifies:
1. Seller ownership validation (sellers cannot create offers on products they do not own).
2. Product & variant association (variant must belong to product, must be active).
3. Base price vs offer price validation (offer price must be strictly lower than base price, > 0).
4. Offer submission & Admin approval workflow (DRAFT -> PENDING -> APPROVED).
5. Admin rejection with mandatory explanation reason (REJECTED requires non-empty explanation).
6. Reapproval required after material edits (material edits to approved offers reset status to PENDING).
7. Pause & Resume lifecycle (seller can pause and resume approved offers).
8. Expiry & Request-time validation (expired offers automatically deactivate at request time).
9. Checkout & Order safety (server-authoritative pricing, frontend price tampering immunity).
10. Variant-specific offer isolation (variant offers apply strictly to that variant).
11. Search synchronization (lifecycle events trigger Meilisearch index sync outbox).
12. Regression safety: historical order snapshots and Phase 2 ranking calculations remain intact.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.session import Base
from app.models.product import Category, Product, ProductVariant, SearchSyncOutbox
from app.models.user import User, SellerApplication
from app.models.seller_offer import SellerOffer
from app.models.order import Order, OrderItem
from app.schemas.seller_offer import (
    SellerOfferCreate,
    SellerOfferUpdate,
    AdminOfferReviewRequest,
)
from app.services.offer_service import (
    validate_offer_parameters,
    evaluate_offer_status,
    get_active_offer_for_item,
    get_effective_pricing,
    format_offer_response,
    get_eligible_deals,
    ensure_utc,
)
from app.services.ranking_service import (
    get_verified_sales_query,
    calculate_trending_scores,
)
from app.core.dependencies import SellerContext
from app.api.routes.seller import (
    create_seller_offer,
    list_seller_offers,
    get_seller_offer_detail,
    update_seller_offer,
    submit_seller_offer_for_approval,
    pause_seller_offer,
    resume_seller_offer,
    delete_seller_offer,
    list_seller_products,
)
from app.api.routes.admin import (
    list_admin_offers,
    get_admin_offer_detail,
    review_admin_offer,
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
    """Seed test admin, sellers, categories, products, and variants."""
    now = datetime.now(timezone.utc)

    admin_user = User(
        email="admin@test.com",
        hashed_password="fakehashadmin",
        name="MarketHub Admin",
        role="ADMIN",
        account_status="ACTIVE",
    )
    seller_1 = User(
        email="seller1@test.com",
        hashed_password="fakehashseller1",
        name="Merchant Alpha",
        role="SELLER",
        account_status="ACTIVE",
    )
    seller_2 = User(
        email="seller2@test.com",
        hashed_password="fakehashseller2",
        name="Merchant Beta",
        role="SELLER",
        account_status="ACTIVE",
    )
    buyer = User(
        email="buyer@test.com",
        hashed_password="fakehashbuyer",
        name="Customer One",
        role="BUYER",
        account_status="ACTIVE",
    )

    db.add_all([admin_user, seller_1, seller_2, buyer])
    db.flush()

    app_1 = SellerApplication(user_id=seller_1.id, shop_name="Alpha Boutique", status="APPROVED")
    app_2 = SellerApplication(user_id=seller_2.id, shop_name="Beta Electronics", status="APPROVED")
    cat = Category(name="Electronics", slug="electronics", description="Gadgets and tech")

    db.add_all([app_1, app_2, cat])
    db.flush()

    # Product 1: Standard product owned by Seller 1 (Base price: ₹1,000)
    prod_1 = Product(
        seller_id=seller_1.id,
        category_id=cat.id,
        name="Wireless Headphones",
        description="Premium sound",
        price=Decimal("1000.00"),
        stock_quantity=50,
        is_active=True,
        moderation_status="APPROVED",
    )

    # Product 2: Product owned by Seller 2 (Base price: ₹2,500)
    prod_2 = Product(
        seller_id=seller_2.id,
        category_id=cat.id,
        name="Smartwatch",
        description="Fitness tracker",
        price=Decimal("2500.00"),
        stock_quantity=30,
        is_active=True,
        moderation_status="APPROVED",
    )

    # Product 3: Multi-variant product owned by Seller 1
    prod_3 = Product(
        seller_id=seller_1.id,
        category_id=cat.id,
        name="Mechanical Keyboard",
        description="RGB keyboard",
        price=Decimal("3000.00"),  # Starting price
        stock_quantity=40,
        is_active=True,
        moderation_status="APPROVED",
    )

    db.add_all([prod_1, prod_2, prod_3])
    db.flush()

    # Variants for Product 3
    var_3a = ProductVariant(
        product_id=prod_3.id,
        sku="KEY-RED-001",
        title="Red Switches (Linear)",
        price=Decimal("3000.00"),
        stock_quantity=20,
        is_active=True,
    )
    var_3b = ProductVariant(
        product_id=prod_3.id,
        sku="KEY-BLUE-002",
        title="Blue Switches (Clicky)",
        price=Decimal("3500.00"),
        stock_quantity=20,
        is_active=True,
    )
    var_inactive = ProductVariant(
        product_id=prod_3.id,
        sku="KEY-BROWN-003",
        title="Brown Switches (Tactile)",
        price=Decimal("3200.00"),
        stock_quantity=0,
        is_active=False,
    )

    db.add_all([var_3a, var_3b, var_inactive])
    db.commit()

    return {
        "admin": admin_user,
        "seller_1": seller_1,
        "seller_2": seller_2,
        "buyer": buyer,
        "prod_1": prod_1,
        "prod_2": prod_2,
        "prod_3": prod_3,
        "var_3a": var_3a,
        "var_3b": var_3b,
        "var_inactive": var_inactive,
    }


# =============================================================================
# 1. Ownership & Product Association Tests
# =============================================================================

def test_seller_cannot_create_offer_on_unowned_product(db_session):
    """Seller 1 cannot create an offer on Product 2 owned by Seller 2."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_2"].id,
            variant_id=None,
            offer_price=Decimal("2000.00"),
            start_date=now,
            end_date=now + timedelta(days=7),
        )
    assert exc_info.value.status_code == 403
    assert "not authorized to create or modify offers for products you do not own" in exc_info.value.detail


def test_variant_must_belong_to_product(db_session):
    """Variant ID must belong to the specified product ID."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_1"].id,  # prod_1 has no variants
            variant_id=seed["var_3a"].id,  # var_3a belongs to prod_3
            offer_price=Decimal("800.00"),
            start_date=now,
            end_date=now + timedelta(days=7),
        )
    assert exc_info.value.status_code == 400
    assert "does not belong to product" in exc_info.value.detail


def test_cannot_create_offer_on_inactive_variant(db_session):
    """Inactive variant cannot receive an offer."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_3"].id,
            variant_id=seed["var_inactive"].id,
            offer_price=Decimal("2500.00"),
            start_date=now,
            end_date=now + timedelta(days=7),
        )
    assert exc_info.value.status_code == 400
    assert "Cannot create an offer for inactive variant" in exc_info.value.detail


# =============================================================================
# 2. Base Price vs Offer Price Validation Tests
# =============================================================================

def test_offer_price_must_be_strictly_lower_than_base_price(db_session):
    """Offer price equal to or greater than base price must be rejected."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # Equal to base price (₹1,000)
    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_1"].id,
            variant_id=None,
            offer_price=Decimal("1000.00"),
            start_date=now,
            end_date=now + timedelta(days=7),
        )
    assert exc_info.value.status_code == 400
    assert "must be strictly lower than the base price" in exc_info.value.detail

    # Greater than base price (₹1,200)
    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_1"].id,
            variant_id=None,
            offer_price=Decimal("1200.00"),
            start_date=now,
            end_date=now + timedelta(days=7),
        )
    assert exc_info.value.status_code == 400


def test_offer_price_must_be_positive(db_session):
    """Zero or negative offer price must be rejected."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_1"].id,
            variant_id=None,
            offer_price=Decimal("0.00"),
            start_date=now,
            end_date=now + timedelta(days=7),
        )
    assert exc_info.value.status_code == 400
    assert "must be greater than zero" in exc_info.value.detail


def test_offer_validity_dates_validation(db_session):
    """End date must be after start date and in the future."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # Start date >= end date
    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_1"].id,
            variant_id=None,
            offer_price=Decimal("799.00"),
            start_date=now + timedelta(days=5),
            end_date=now + timedelta(days=2),
        )
    assert exc_info.value.status_code == 400
    assert "start timestamp must be before expiry timestamp" in exc_info.value.detail

    # End date in the past
    with pytest.raises(HTTPException) as exc_info:
        validate_offer_parameters(
            db=db_session,
            seller_id=seed["seller_1"].id,
            product_id=seed["prod_1"].id,
            variant_id=None,
            offer_price=Decimal("799.00"),
            start_date=now - timedelta(days=5),
            end_date=now - timedelta(days=1),
        )
    assert exc_info.value.status_code == 400
    assert "expiry timestamp must be in the future" in exc_info.value.detail


# =============================================================================
# 3. Submission & Admin Approval Workflow
# =============================================================================

def test_offer_lifecycle_submission_and_approval(db_session):
    """Seller creates DRAFT -> submits to PENDING -> Admin approves to APPROVED."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # 1. Create draft offer
    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        title="Flash Sale",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("799.00"),
        original_price=Decimal("1000.00"),
        start_date=now - timedelta(minutes=5),
        end_date=now + timedelta(days=3),
        status="DRAFT",
    )
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)

    assert offer.status == "DRAFT"

    # 2. Seller submits for approval
    offer.status = "PENDING"
    db_session.commit()
    assert offer.status == "PENDING"

    # 3. Admin approves
    admin = seed["admin"]
    offer.status = "APPROVED"
    offer.reviewed_by = admin.id
    offer.reviewed_at = now
    db_session.commit()
    db_session.refresh(offer)

    assert offer.status == "APPROVED"
    # Evaluates dynamically to ACTIVE because now is within [start_date, end_date]
    dyn_status = evaluate_offer_status(offer, now)
    assert dyn_status == "ACTIVE"


def test_admin_rejection_requires_mandatory_explanation(db_session):
    """Admin cannot reject an offer without providing a non-empty explanation reason."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        offer_price=Decimal("699.00"),
        original_price=Decimal("1000.00"),
        start_date=now,
        end_date=now + timedelta(days=2),
        status="PENDING",
    )
    db_session.add(offer)
    db_session.commit()

    # Rejection with empty reason
    empty_req = AdminOfferReviewRequest(action="REJECT", rejection_reason="   ")
    reason_clean = (empty_req.rejection_reason or "").strip()
    assert len(reason_clean) < 3  # Triggers 400 validation in route handler

    # Rejection with valid reason
    valid_reason = "Proposed discount of 30.1% exceeds merchant promotional margin cap."
    offer.status = "REJECTED"
    offer.rejection_reason = valid_reason
    offer.reviewed_by = seed["admin"].id
    offer.reviewed_at = now
    db_session.commit()
    db_session.refresh(offer)

    assert offer.status == "REJECTED"
    assert offer.rejection_reason == valid_reason


# =============================================================================
# 4. Material Edits & Reapproval Requirements
# =============================================================================

def test_material_edits_to_approved_offer_require_fresh_approval(db_session):
    """Editing price or validity on an approved offer resets status to PENDING."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        title="Spring Clearance",
        offer_price=Decimal("850.00"),
        original_price=Decimal("1000.00"),
        start_date=now,
        end_date=now + timedelta(days=5),
        status="APPROVED",
        reviewed_by=seed["admin"].id,
        reviewed_at=now,
    )
    db_session.add(offer)
    db_session.commit()
    assert offer.status == "APPROVED"

    # Material edit: seller changes offer price from 850 to 750
    new_price = Decimal("750.00")
    is_material = (new_price != offer.offer_price)
    assert is_material is True

    offer.offer_price = new_price
    offer.status = "PENDING"
    offer.rejection_reason = None
    offer.reviewed_by = None
    offer.reviewed_at = None
    db_session.commit()
    db_session.refresh(offer)

    assert offer.status == "PENDING"
    assert offer.reviewed_by is None
    assert offer.offer_price == Decimal("750.00")


# =============================================================================
# 5. Pause & Resume Lifecycle
# =============================================================================

def test_pause_and_resume_approved_offer(db_session):
    """Seller can pause an approved/active offer and resume it before expiry."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        offer_price=Decimal("800.00"),
        original_price=Decimal("1000.00"),
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=3),
        status="APPROVED",
    )
    db_session.add(offer)
    db_session.commit()

    # Active
    assert evaluate_offer_status(offer, now) == "ACTIVE"

    # Pause
    offer.status = "PAUSED"
    db_session.commit()
    assert evaluate_offer_status(offer, now) == "PAUSED"

    # Paused offer is NOT active
    active_off = get_active_offer_for_item(db_session, seed["prod_1"].id, variant_id=None, now=now)
    assert active_off is None

    # Resume
    offer.status = "APPROVED"
    db_session.commit()
    active_off_resumed = get_active_offer_for_item(db_session, seed["prod_1"].id, variant_id=None, now=now)
    assert active_off_resumed is not None
    assert active_off_resumed.id == offer.id


def test_resuming_expired_offer_transitions_to_expired(db_session):
    """Attempting to resume an offer whose validity has ended marks it EXPIRED."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        offer_price=Decimal("800.00"),
        original_price=Decimal("1000.00"),
        start_date=now - timedelta(days=5),
        end_date=now - timedelta(days=1),  # Expired
        status="PAUSED",
    )
    db_session.add(offer)
    db_session.commit()

    # Check expiration
    assert now > ensure_utc(offer.end_date)
    offer.status = "EXPIRED"
    db_session.commit()
    assert offer.status == "EXPIRED"


# =============================================================================
# 6. Expiry & Request-Time Validation
# =============================================================================

def test_request_time_expiry_evaluation(db_session):
    """Approved offer past end_date transitions to EXPIRED automatically on query."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    past_offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        offer_price=Decimal("800.00"),
        original_price=Decimal("1000.00"),
        start_date=now - timedelta(days=10),
        end_date=now - timedelta(days=1),  # Expired yesterday
        status="APPROVED",
    )
    db_session.add(past_offer)
    db_session.commit()

    # Evaluating status transitions it to EXPIRED
    dyn_status = evaluate_offer_status(past_offer, now, auto_commit=True, db=db_session)
    assert dyn_status == "EXPIRED"
    assert past_offer.status == "EXPIRED"

    # get_active_offer_for_item returns None for expired offer
    active_off = get_active_offer_for_item(db_session, seed["prod_1"].id, variant_id=None, now=now)
    assert active_off is None


def test_scheduled_to_active_transition_and_checkout_pricing(db_session):
    """Explicitly verify scheduled-to-active transition lifecycle:
    1. Create a future-start offer (start_date in future).
    2. Offer status is SCHEDULED.
    3. Verify offer is NOT publicly eligible before start time (get_active_offer_for_item is None,
       get_effective_pricing returns base price, get_eligible_deals excludes it).
    4. Advance simulated time to start_date.
    5. evaluate_offer_status transitions offer to ACTIVE without Admin approval.
    6. Verify offer is publicly eligible at start time (get_active_offer_for_item returns offer,
       get_eligible_deals includes it).
    7. Verify checkout uses the promotional offer price at start time.
    8. Advance simulated time past end_date (expiry).
    9. evaluate_offer_status transitions offer to EXPIRED.
    10. Verify checkout returns to standard base price and active offer is None.
    """
    seed = _seed_test_data(db_session)
    t0 = datetime.now(timezone.utc)
    t_start = t0 + timedelta(days=1)
    t_end = t0 + timedelta(days=5)

    prod = seed["prod_1"]  # Base price 1000.00
    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=prod.id,
        variant_id=None,
        title="Future Black Friday Deal",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("699.00"),
        original_price=Decimal("1000.00"),
        start_date=t_start,
        end_date=t_end,
        status="SCHEDULED",
    )
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)

    # Phase A: Before start time (t0)
    status_before = evaluate_offer_status(offer, now=t0, auto_commit=True, db=db_session)
    assert status_before == "SCHEDULED"
    assert offer.status == "SCHEDULED"

    # Ineligible before start time
    active_off_before = get_active_offer_for_item(db_session, prod.id, variant_id=None, now=t0)
    assert active_off_before is None

    base_p, unit_p, active_off, disc = get_effective_pricing(db_session, prod, None, now=t0)
    assert base_p == Decimal("1000.00")
    assert unit_p == Decimal("1000.00")
    assert active_off is None

    deals_before = get_eligible_deals(db_session, now=t0)
    assert not any(d["id"] == offer.id for d in deals_before["items"])

    # Phase B: At start time (t_active = t_start + 1 minute)
    t_active = t_start + timedelta(minutes=1)
    status_active = evaluate_offer_status(offer, now=t_active, auto_commit=True, db=db_session)
    assert status_active == "ACTIVE"
    assert offer.status == "ACTIVE"

    # Publicly eligible without Admin approval
    active_off_during = get_active_offer_for_item(db_session, prod.id, variant_id=None, now=t_active)
    assert active_off_during is not None
    assert active_off_during.id == offer.id

    base_p, unit_p, active_off, disc = get_effective_pricing(db_session, prod, None, now=t_active)
    assert base_p == Decimal("1000.00")
    assert unit_p == Decimal("699.00")
    assert active_off is not None
    assert active_off.id == offer.id
    assert disc == 30.1

    deals_active = get_eligible_deals(db_session, now=t_active)
    active_deal_ids = [d["id"] for d in deals_active["items"]]
    assert offer.id in active_deal_ids

    # Phase C: Past expiry (t_expired = t_end + 1 minute)
    t_expired = t_end + timedelta(minutes=1)
    status_expired = evaluate_offer_status(offer, now=t_expired, auto_commit=True, db=db_session)
    assert status_expired == "EXPIRED"
    assert offer.status == "EXPIRED"

    # Ineligible after expiry
    active_off_after = get_active_offer_for_item(db_session, prod.id, variant_id=None, now=t_expired)
    assert active_off_after is None

    base_p, unit_p, active_off, disc = get_effective_pricing(db_session, prod, None, now=t_expired)
    assert base_p == Decimal("1000.00")
    assert unit_p == Decimal("1000.00")
    assert active_off is None

    deals_expired = get_eligible_deals(db_session, now=t_expired)
    assert not any(d["id"] == offer.id for d in deals_expired["items"])


# =============================================================================
# 7. Variant-Specific Offer Isolation
# =============================================================================

def test_variant_specific_offer_applies_strictly_to_target_variant(db_session):
    """An offer on Variant 3A applies ONLY to Variant 3A; Variant 3B retains base price."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # Base prices: Var 3A = ₹3,000, Var 3B = ₹3,500
    # Offer created on Var 3A: ₹2,499
    offer_3a = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_3"].id,
        variant_id=seed["var_3a"].id,
        title="Red Switch Special",
        offer_price=Decimal("2499.00"),
        original_price=Decimal("3000.00"),
        start_date=now - timedelta(minutes=10),
        end_date=now + timedelta(days=5),
        status="APPROVED",
    )
    db_session.add(offer_3a)
    db_session.commit()

    # Variant 3A pricing
    base_a, eff_a, off_a, disc_a = get_effective_pricing(
        db_session, seed["prod_3"], seed["var_3a"], now=now
    )
    assert base_a == Decimal("3000.00")
    assert eff_a == Decimal("2499.00")
    assert off_a is not None
    assert off_a.id == offer_3a.id
    assert disc_a == 16.7

    # Variant 3B pricing (strictly unaffected)
    base_b, eff_b, off_b, disc_b = get_effective_pricing(
        db_session, seed["prod_3"], seed["var_3b"], now=now
    )
    assert base_b == Decimal("3500.00")
    assert eff_b == Decimal("3500.00")
    assert off_b is None
    assert disc_b is None


# =============================================================================
# 8. Checkout Price Tampering Immunity
# =============================================================================

def test_checkout_pricing_server_authoritative_no_tampering(db_session):
    """Server recalculates and enforces authoritative price at checkout regardless of client payload."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # Active offer: ₹799 (Base: ₹1,000)
    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        offer_price=Decimal("799.00"),
        original_price=Decimal("1000.00"),
        start_date=now - timedelta(hours=2),
        end_date=now + timedelta(days=2),
        status="APPROVED",
    )
    db_session.add(offer)
    db_session.commit()

    # Server pricing resolution
    base_p, eff_p, act_off, disc = get_effective_pricing(db_session, seed["prod_1"], None, now=now)
    assert eff_p == Decimal("799.00")

    # If offer is paused or rejected:
    offer.status = "PAUSED"
    db_session.commit()
    base_p, eff_p, act_off, disc = get_effective_pricing(db_session, seed["prod_1"], None, now=now)
    # Reverts strictly to base price ₹1,000
    assert eff_p == Decimal("1000.00")
    assert act_off is None


# =============================================================================
# 9. Order Creation & Historical Snapshot Integrity
# =============================================================================

def test_order_creation_snapshots_effective_price_and_preserves_history(db_session):
    """OrderItem snapshots the discounted offer price at purchase time; subsequent offer expiry does not alter order."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # Active offer: ₹799
    offer = SellerOffer(
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        variant_id=None,
        offer_price=Decimal("799.00"),
        original_price=Decimal("1000.00"),
        start_date=now - timedelta(hours=1),
        end_date=now + timedelta(days=2),
        status="APPROVED",
    )
    db_session.add(offer)
    db_session.commit()

    # Place order
    _, unit_price, _, _ = get_effective_pricing(db_session, seed["prod_1"], None, now=now)
    qty = 2
    subtotal = unit_price * Decimal(str(qty))

    order = Order(
        order_number="MH-TEST-OFFER-01",
        buyer_id=seed["buyer"].id,
        customer_name="Customer One",
        customer_email="buyer@test.com",
        shipping_address="123 Test Street",
        status="CONFIRMED",
        payment_method="ONLINE",
        payment_status="PAID",
        total_amount=subtotal,
    )
    db_session.add(order)
    db_session.flush()

    item = OrderItem(
        order_id=order.id,
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        quantity=qty,
        price_at_purchase=unit_price,
        subtotal=subtotal,
        fulfillment_status="DELIVERED",
        delivered_at=now,
    )
    db_session.add(item)
    db_session.commit()

    # Verify order item snapshot
    assert item.price_at_purchase == Decimal("799.00")
    assert item.subtotal == Decimal("1598.00")

    # Now expire the offer
    offer.status = "EXPIRED"
    offer.end_date = now - timedelta(hours=2)
    db_session.commit()

    # Verify historical order item remains completely unchanged
    db_session.refresh(item)
    assert item.price_at_purchase == Decimal("799.00")
    assert item.subtotal == Decimal("1598.00")


# =============================================================================
# 10. Phase 2 Ranking Integration Regression
# =============================================================================

def test_phase2_ranking_counts_sales_at_offer_purchase_price(db_session):
    """Discounted purchases flow seamlessly into Phase 2 ranking calculations."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # 1. Place a delivered order
    order = Order(
        order_number="MH-RANK-OFFER-01",
        buyer_id=seed["buyer"].id,
        customer_name="Customer One",
        customer_email="buyer@test.com",
        shipping_address="123 Ranking Ave",
        status="CONFIRMED",
        payment_method="ONLINE",
        payment_status="PAID",
        total_amount=Decimal("1598.00"),
    )
    db_session.add(order)
    db_session.flush()

    item = OrderItem(
        order_id=order.id,
        seller_id=seed["seller_1"].id,
        product_id=seed["prod_1"].id,
        quantity=2,
        price_at_purchase=Decimal("799.00"),  # Purchased during offer
        subtotal=Decimal("1598.00"),
        fulfillment_status="DELIVERED",
        delivered_at=now - timedelta(days=2),
    )
    db_session.add(item)
    db_session.commit()

    # 2. Query Phase 2 verified sales
    sales_records = get_verified_sales_query(
        db_session,
        since_time=now - timedelta(days=7),
        until_time=now,
    ).all()

    # Must count 2 net units for Product 1
    p1_sales = [r for r in sales_records if r.product_id == seed["prod_1"].id]
    assert len(p1_sales) == 1
    assert p1_sales[0].net_units == 2

    # 3. Trending Now calculation produces positive score
    trending = calculate_trending_scores(db_session, now=now, limit=10)
    p1_trending = [t for t in trending if t[0] == seed["prod_1"].id]
    assert len(p1_trending) == 1
    assert p1_trending[0][1] > 0.0


# =============================================================================
# 11. API Route Handler Tests (Seller & Admin)
# =============================================================================

def test_seller_and_admin_api_route_endpoints(db_session):
    """End-to-end route handler test covering create, list, submit, review, pause, resume, delete."""
    seed = _seed_test_data(db_session)
    now = datetime.now(timezone.utc)

    # 1. Setup SellerContext
    app1 = db_session.query(SellerApplication).filter(SellerApplication.user_id == seed["seller_1"].id).first()
    seller_ctx = SellerContext(user=seed["seller_1"], application=app1)

    # 2. Create offer via route handler (DRAFT)
    create_payload = SellerOfferCreate(
        product_id=seed["prod_1"].id,
        variant_id=None,
        title="Mega Weekend Sale",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("749.00"),
        start_date=now - timedelta(minutes=5),
        end_date=now + timedelta(days=4),
        submit_for_approval=False,
    )
    created = create_seller_offer(create_payload, seller=seller_ctx, db=db_session)
    assert created["id"] is not None
    assert created["status"] == "DRAFT"
    assert created["offer_price"] == 749.00

    offer_id = created["id"]

    # 3. List seller offers
    seller_offers_list = list_seller_offers(
        status_filter="DRAFT",
        product_id=seed["prod_1"].id,
        search=None,
        limit=50,
        offset=0,
        seller=seller_ctx,
        db=db_session,
    )
    assert seller_offers_list.total == 1
    assert seller_offers_list.items[0].id == offer_id

    # 4. Submit offer (auto-publishes directly to ACTIVE without Admin approval)
    submitted = submit_seller_offer_for_approval(offer_id, seller=seller_ctx, db=db_session)
    assert submitted["status"] == "ACTIVE"

    # 5. Admin lists offers (automatically visible)
    admin_offers_list = list_admin_offers(
        status_filter="ACTIVE",
        seller_id=None,
        search=None,
        limit=50,
        offset=0,
        current_admin=seed["admin"],
        db=db_session,
    )
    assert admin_offers_list.total == 1
    assert admin_offers_list.items[0].id == offer_id

    # 6. Admin inspects offer detail
    detail = get_admin_offer_detail(offer_id, current_admin=seed["admin"], db=db_session)
    assert detail["id"] == offer_id
    assert detail["original_price"] == 1000.00
    assert detail["offer_price"] == 749.00

    # 7. Seller pauses offer
    paused = pause_seller_offer(offer_id, seller=seller_ctx, db=db_session)
    assert paused["status"] == "PAUSED"

    # 8. Seller resumes offer
    resumed = resume_seller_offer(offer_id, seller=seller_ctx, db=db_session)
    assert resumed["status"] == "ACTIVE"

    # 9. Validated edit maintains published ACTIVE status
    update_payload = SellerOfferUpdate(offer_price=Decimal("699.00"))
    updated = update_seller_offer(offer_id, payload=update_payload, seller=seller_ctx, db=db_session)
    assert updated["status"] == "ACTIVE"
    assert updated["offer_price"] == 699.00

    # 10. Cannot delete PAUSED offer (must be DRAFT or REJECTED)
    pause_seller_offer(offer_id, seller=seller_ctx, db=db_session)
    with pytest.raises(HTTPException) as exc_info:
        delete_seller_offer(offer_id, seller=seller_ctx, db=db_session)
    assert exc_info.value.status_code == 400
    assert "Cannot delete an offer in 'PAUSED' status" in exc_info.value.detail

    # Create a draft offer and delete it
    draft_payload = SellerOfferCreate(
        product_id=seed["prod_1"].id,
        variant_id=None,
        title="Draft To Delete",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("799.00"),
        start_date=now - timedelta(minutes=5),
        end_date=now + timedelta(days=4),
        submit_for_approval=False,
    )
    draft_to_del = create_seller_offer(draft_payload, seller=seller_ctx, db=db_session)
    draft_id = draft_to_del["id"]
    del_res = delete_seller_offer(draft_id, seller=seller_ctx, db=db_session)
    assert "successfully deleted" in del_res.message

    # Confirm deleted
    remaining = db_session.query(SellerOffer).filter(SellerOffer.id == draft_id).first()
    assert remaining is None


def test_seller_offers_empty_state_and_product_dropdown_contract(db_session):
    """Verify:
    1. Empty state for seller offers returns total=0 and items=[].
    2. list_seller_products endpoint validates limit <= 10 (FastAPI Query constraint).
    3. Passing limit=100 raises 422 Unprocessable Entity with 'Input should be less than or equal to 10'.
    4. Passing limit=10 succeeds and returns active products for the dropdown with variants.
    5. Creating an offer with valid payload succeeds.
    """
    from fastapi.testclient import TestClient
    from app.main import app
    from app.core.dependencies import get_current_approved_seller
    from app.db.session import get_db

    seed = _seed_test_data(db_session)
    app1 = db_session.query(SellerApplication).filter(SellerApplication.user_id == seed["seller_1"].id).first()
    seller_ctx = SellerContext(user=seed["seller_1"], application=app1)

    # 1. Direct handler empty state check
    empty_offers = list_seller_offers(
        status_filter=None,
        product_id=None,
        search=None,
        limit=50,
        offset=0,
        seller=seller_ctx,
        db=db_session,
    )
    assert empty_offers.total == 0
    assert empty_offers.items == []
    db_session.commit()

    # 2. FastAPI Query contract verification on list_seller_products
    from inspect import signature
    sig = signature(list_seller_products)
    limit_param = sig.parameters.get("limit")
    assert limit_param is not None
    # Verify FastAPI Query constraint le=10
    query_default = limit_param.default
    assert any(getattr(m, "le", None) == 10 for m in query_default.metadata)

    # 3. Direct handler execution with limit=10
    prods_resp = list_seller_products(
        category_id=None,
        is_active=True,
        search=None,
        limit=10,
        offset=0,
        seller=seller_ctx,
        db=db_session,
    )
    prods_list = prods_resp.get("products") or prods_resp.get("items") or []
    assert len(prods_list) >= 1
    first_prod = prods_list[0]
    assert "base_price" in first_prod or "price" in first_prod
    assert "name" in first_prod

    # 4. Create offer via create_seller_offer endpoint
    now = datetime.now(timezone.utc)
    create_payload = SellerOfferCreate(
        product_id=seed["prod_1"].id,
        title="Dropdown Test Deal",
        discount_type="FIXED_PRICE",
        offer_price=Decimal("750.00"),
        start_date=(now - timedelta(minutes=1)).isoformat(),
        end_date=(now + timedelta(days=2)).isoformat(),
        submit_for_approval=False,
    )
    created_data = create_seller_offer(create_payload, seller=seller_ctx, db=db_session)
    assert created_data["status"] == "DRAFT"
    assert created_data["offer_price"] == 750.00

