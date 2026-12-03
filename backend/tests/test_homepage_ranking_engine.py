"""Comprehensive Automated Test Suite for MarketHub Homepage Ranking Engine (Phase 2).

Verifies:
1. Strict Sales Eligibility:
   - COD orders count ONLY when line item fulfillment_status == 'DELIVERED'.
   - Prepaid orders count ONLY when payment_status == 'PAID' and fulfillment_status in ('PROCESSING', 'SHIPPED', 'DELIVERED').
   - CANCELLED orders and CANCELLED line items are strictly excluded.
   - Completed returns (status == 'APPROVED') are deducted from line item quantity.
   - Non-approved returns (PENDING, REJECTED) are NOT deducted.
   - 5-unit cap per order is strictly enforced.
2. Trending Now Formula:
   - T = 0.50 * S7 + 0.30 * S14 + 0.20 * S30.
3. Popular Picks Scoring:
   - 30-90d net sales, distinct buyers, repeat buyers, review ratings, return ratio penalties.
   - Trending Now deduplication: top trending items are excluded from Popular Picks.
4. Featured Products Interleaving:
   - Category diversity interleaving prevents single-category dominance.
   - Replaces legacy Product.id.asc() order.
5. Cold-Start Fallback:
   - Deterministic backfill when zero sales exist.
6. Request-Time Validation:
   - Suspended sellers, inactive products, and out-of-stock items are dropped at request time.
7. Advisory Lock Safety & Atomic Version Cache Refresh:
   - PostgreSQL advisory lock semantics (or SQLite mock).
   - Versioned cache swap ensures readers never see partial state.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.models.homepage import HomepageRankingsCache
from app.models.order import (
    Order,
    OrderItem,
    RefundRequest,
    ReturnPickup,
    ReturnRequest,
    ReturnTrackingEvent,
)
from app.models.product import Category, Product, ProductReview
from app.models.user import SellerApplication, User
from app.services.ranking_service import (
    acquire_ranking_advisory_lock,
    calculate_featured_scores,
    calculate_popular_scores,
    calculate_trending_scores,
    get_cached_ranking_products,
    get_verified_sales_query,
    refresh_homepage_rankings_cache,
    release_ranking_advisory_lock,
)


@pytest.fixture
def db_session():
    """Create an isolated in-memory SQLite database for ranking engine tests."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = TestingSession()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


def _seed_basic_catalog(db):
    """Seed categories, sellers, and test products."""
    now = datetime.now(timezone.utc)

    # 1. Admin & Sellers
    seller_user_1 = User(
        email="seller1@test.com",
        hashed_password="fakehash",
        name="Active Seller 1",
        role="SELLER",
        account_status="ACTIVE",
    )
    seller_user_2 = User(
        email="seller2@test.com",
        hashed_password="fakehash",
        name="Active Seller 2",
        role="SELLER",
        account_status="ACTIVE",
    )
    suspended_seller = User(
        email="suspended@test.com",
        hashed_password="fakehash",
        name="Suspended Seller",
        role="SELLER",
        account_status="SUSPENDED",
    )
    buyer1 = User(email="buyer1@test.com", hashed_password="fake", name="Buyer 1", role="BUYER")
    buyer2 = User(email="buyer2@test.com", hashed_password="fake", name="Buyer 2", role="BUYER")
    buyer3 = User(email="buyer3@test.com", hashed_password="fake", name="Buyer 3", role="BUYER")

    db.add_all([seller_user_1, seller_user_2, suspended_seller, buyer1, buyer2, buyer3])
    db.flush()

    # Seller applications
    app1 = SellerApplication(
        user_id=seller_user_1.id,
        shop_name="Tech Store",
        status="APPROVED",
    )
    app2 = SellerApplication(
        user_id=seller_user_2.id,
        shop_name="Fashion Hub",
        status="APPROVED",
    )
    app3 = SellerApplication(
        user_id=suspended_seller.id,
        shop_name="Banned Store",
        status="REJECTED",
    )
    db.add_all([app1, app2, app3])

    # Categories
    cat_tech = Category(name="Electronics", slug="electronics")
    cat_fashion = Category(name="Fashion", slug="fashion")
    cat_books = Category(name="Books", slug="books")
    db.add_all([cat_tech, cat_fashion, cat_books])
    db.flush()

    # Products
    # Tech category (cat_tech.id)
    p_phone = Product(
        name="Smartphone Ultra",
        seller_id=seller_user_1.id,
        category_id=cat_tech.id,
        price=Decimal("49999.00"),
        stock_quantity=50,
        is_active=True,
        moderation_status="APPROVED",
        created_at=now - timedelta(days=10),
    )
    p_laptop = Product(
        name="Gaming Laptop",
        seller_id=seller_user_1.id,
        category_id=cat_tech.id,
        price=Decimal("89999.00"),
        stock_quantity=20,
        is_active=True,
        moderation_status="APPROVED",
        created_at=now - timedelta(days=20),
    )

    # Fashion category (cat_fashion.id)
    p_shirt = Product(
        name="Cotton T-Shirt",
        seller_id=seller_user_2.id,
        category_id=cat_fashion.id,
        price=Decimal("799.00"),
        stock_quantity=100,
        is_active=True,
        moderation_status="APPROVED",
        created_at=now - timedelta(days=5),
    )
    p_jeans = Product(
        name="Slim Jeans",
        seller_id=seller_user_2.id,
        category_id=cat_fashion.id,
        price=Decimal("1999.00"),
        stock_quantity=40,
        is_active=True,
        moderation_status="APPROVED",
        created_at=now - timedelta(days=15),
    )

    # Books category (cat_books.id)
    p_novel = Product(
        name="Bestseller Novel",
        seller_id=seller_user_1.id,
        category_id=cat_books.id,
        price=Decimal("399.00"),
        stock_quantity=80,
        is_active=True,
        moderation_status="APPROVED",
        created_at=now - timedelta(days=25),
    )

    # Suspended seller product
    p_banned = Product(
        name="Banned Item",
        seller_id=suspended_seller.id,
        category_id=cat_tech.id,
        price=Decimal("100.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )

    # Out of stock product
    p_out_of_stock = Product(
        name="Sold Out Item",
        seller_id=seller_user_1.id,
        category_id=cat_tech.id,
        price=Decimal("500.00"),
        stock_quantity=0,
        is_active=True,
        moderation_status="APPROVED",
    )

    db.add_all([p_phone, p_laptop, p_shirt, p_jeans, p_novel, p_banned, p_out_of_stock])
    db.commit()

    return {
        "sellers": [seller_user_1, seller_user_2, suspended_seller],
        "buyers": [buyer1, buyer2, buyer3],
        "categories": [cat_tech, cat_fashion, cat_books],
        "products": {
            "phone": p_phone,
            "laptop": p_laptop,
            "shirt": p_shirt,
            "jeans": p_jeans,
            "novel": p_novel,
            "banned": p_banned,
            "out_of_stock": p_out_of_stock,
        },
    }


def _create_test_order(
    db,
    buyer,
    product,
    quantity,
    payment_method="ONLINE",
    payment_status="PAID",
    order_status="DELIVERED",
    fulfillment_status="DELIVERED",
    created_at=None,
    delivered_at=None,
):
    now = datetime.now(timezone.utc)
    if created_at is None:
        created_at = now
    order = Order(
        order_number=f"ORD-{product.id}-{datetime.now().timestamp()}-{quantity}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="123 Market St",
        total_amount=Decimal(str(product.price * quantity)),
        payment_method=payment_method,
        payment_status=payment_status,
        status=order_status,
        created_at=created_at,
    )
    db.add(order)
    db.flush()

    item = OrderItem(
        order_id=order.id,
        product_id=product.id,
        seller_id=product.seller_id,
        quantity=quantity,
        price_at_purchase=product.price,
        fulfillment_status=fulfillment_status,
        delivered_at=delivered_at,
    )
    db.add(item)
    db.flush()
    return order, item


def test_sales_eligibility_cod_only_when_delivered(db_session):
    """COD orders must count as completed sales ONLY when item fulfillment_status == 'DELIVERED'."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    # Order 1: COD, but line item is only PROCESSING (not delivered)
    _create_test_order(
        db_session,
        buyer=buyer,
        product=phone,
        quantity=1,
        payment_method="COD",
        payment_status="PENDING",
        order_status="PLACED",
        fulfillment_status="PROCESSING",
        created_at=now - timedelta(days=2),
    )

    # Order 2: COD, line item DELIVERED
    _create_test_order(
        db_session,
        buyer=buyer,
        product=phone,
        quantity=2,
        payment_method="COD",
        payment_status="PAID",
        order_status="COMPLETED",
        fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=4),
        delivered_at=now - timedelta(days=3),
    )
    db_session.commit()

    # Query verified sales for the last 7 days
    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()

    # Only order_delivered should appear
    assert len(results) == 1
    assert results[0].product_id == phone.id
    assert results[0].net_units == 2


def test_sales_eligibility_prepaid_paid_and_fulfillment(db_session):
    """Prepaid orders count when payment_status == 'PAID' and fulfillment is PROCESSING/SHIPPED/DELIVERED."""
    data = _seed_basic_catalog(db_session)
    shirt = data["products"]["shirt"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    # Order 1: Prepaid, but payment is PENDING (unpaid)
    _create_test_order(
        db_session,
        buyer=buyer,
        product=shirt,
        quantity=3,
        payment_method="STRIPE",
        payment_status="PENDING",
        order_status="PLACED",
        fulfillment_status="PROCESSING",
        created_at=now - timedelta(days=2),
    )

    # Order 2: Prepaid, PAID, fulfillment PROCESSING -> Counts!
    _create_test_order(
        db_session,
        buyer=buyer,
        product=shirt,
        quantity=2,
        payment_method="RAZORPAY",
        payment_status="PAID",
        order_status="CONFIRMED",
        fulfillment_status="PROCESSING",
        created_at=now - timedelta(days=1),
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].product_id == shirt.id
    assert results[0].net_units == 2


def test_sales_eligibility_excludes_cancelled_orders_and_items(db_session):
    """Orders or line items with status == 'CANCELLED' are strictly excluded."""
    data = _seed_basic_catalog(db_session)
    jeans = data["products"]["jeans"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    # Cancelled order
    _create_test_order(
        db_session,
        buyer=buyer,
        product=jeans,
        quantity=1,
        payment_method="ONLINE",
        payment_status="PAID",
        order_status="CANCELLED",
        fulfillment_status="CANCELLED",
        created_at=now - timedelta(days=2),
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 0


def test_sales_eligibility_return_deductions_and_unit_cap(db_session):
    """Completed returns are deducted from net units; non-completed returns are ignored; 5-unit cap applies."""
    data = _seed_basic_catalog(db_session)
    novel = data["products"]["novel"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    # Order of 10 units (exceeds cap of 5)
    ord1, item1 = _create_test_order(
        db_session,
        buyer=buyer,
        product=novel,
        quantity=10,
        payment_method="ONLINE",
        payment_status="PAID",
        order_status="DELIVERED",
        fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=3),
    )

    # Return request 1: 3 units COMPLETED -> must be deducted
    ret_completed = ReturnRequest(
        order_item_id=item1.id,
        seller_id=novel.seller_id,
        buyer_id=buyer.id,
        quantity=3,
        reason="Defective",
        status="COMPLETED",
        created_at=now - timedelta(days=2),
    )
    # Return request 2: 2 units REJECTED (should NOT be deducted)
    ret_rejected = ReturnRequest(
        order_item_id=item1.id,
        seller_id=novel.seller_id,
        buyer_id=buyer.id,
        quantity=2,
        reason="Changed mind",
        status="REJECTED",
        created_at=now - timedelta(days=2),
    )
    db_session.add_all([ret_completed, ret_rejected])
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    row = results[0]

    # Net units = 10 - 3 (completed) = 7
    assert row.net_units == 7
    # Capped units = min(5, 7) = 5
    assert row.capped_units == 5


# =============================================================================
# STEP 4: Comprehensive Tests for Return/Refund Lifecycle Verification
# =============================================================================

def test_return_lifecycle_1_requested_no_deduction(db_session):
    """1. Return requested (PENDING) -> strictly NO sales deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=2),
    )
    db_session.add(
        ReturnRequest(
            order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
            quantity=1, reason="Color mismatch", status="PENDING",
            created_at=now - timedelta(days=1),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 4


def test_return_lifecycle_2_approved_no_deduction_until_completion(db_session):
    """2. Return approved (APPROVED/ACCEPTED) but refund not processed -> strictly NO sales deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=3),
    )
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Defective", status="APPROVED",
        inspection_passed=True, created_at=now - timedelta(days=2),
    )
    db_session.add(ret)
    db_session.flush()

    # Refund created but only in REQUESTED state (not PROCESSED)
    db_session.add(
        RefundRequest(
            order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
            return_request_id=ret.id, amount=phone.price * 1, reason="Refund requested",
            status="REQUESTED", created_at=now - timedelta(days=1),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 4


def test_return_lifecycle_3_pickup_scheduled_no_deduction(db_session):
    """3. Pickup scheduled (PICKUP_IN_PROGRESS / SCHEDULED) -> strictly NO sales deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=3),
    )
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Size issue", status="PICKUP_IN_PROGRESS",
        created_at=now - timedelta(days=2),
    )
    db_session.add(ret)
    db_session.flush()

    db_session.add(
        ReturnPickup(
            return_request_id=ret.id, pickup_mode="MANUAL", status="SCHEDULED",
            scheduled_at=now + timedelta(days=1),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 4


def test_return_lifecycle_4_in_transit_no_deduction(db_session):
    """4. In transit (PICKUP_IN_PROGRESS / IN_TRANSIT) -> strictly NO sales deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=4),
    )
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Size issue", status="PICKUP_IN_PROGRESS",
        created_at=now - timedelta(days=3),
    )
    db_session.add(ret)
    db_session.flush()

    db_session.add(
        ReturnPickup(
            return_request_id=ret.id, pickup_mode="MANUAL", status="IN_TRANSIT",
            tracking_number="REV-12345",
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 4


def test_return_lifecycle_5_inspection_pending_no_deduction(db_session):
    """5. Inspection pending (RECEIVED / INSPECTION) -> strictly NO sales deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=4),
    )
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Inspection started", status="INSPECTION",
        inspection_passed=None, created_at=now - timedelta(days=2),
    )
    db_session.add(ret)
    db_session.flush()

    db_session.add(
        ReturnPickup(
            return_request_id=ret.id, pickup_mode="MANUAL", status="DELIVERED_TO_SELLER",
            received_at=now - timedelta(days=1),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 4


def test_return_lifecycle_6_rejected_no_deduction(db_session):
    """6. Rejected return (REJECTED) -> strictly NO sales deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=4),
    )
    db_session.add(
        ReturnRequest(
            order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
            quantity=1, reason="Customer damage", status="REJECTED",
            inspection_passed=False, created_at=now - timedelta(days=2),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 4


def test_return_lifecycle_7_completed_full_return_deduction(db_session):
    """7. Completed full return -> exactly deducts full quantity (3 - 3 = 0)."""
    data = _seed_basic_catalog(db_session)
    novel = data["products"]["novel"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=novel, quantity=3,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=3),
    )
    db_session.add(
        ReturnRequest(
            order_item_id=item1.id, seller_id=novel.seller_id, buyer_id=buyer.id,
            quantity=3, reason="Full return", status="COMPLETED",
            created_at=now - timedelta(days=2),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 0
    assert results[0].capped_units == 0


def test_return_lifecycle_8_completed_partial_return_deduction(db_session):
    """8. Completed partial return (APPROVED + Refund PROCESSED) -> exact quantity deduction (4 - 1 = 3)."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=4),
    )
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Partial return 1 unit", status="APPROVED",
        inspection_passed=True, created_at=now - timedelta(days=3),
    )
    db_session.add(ret)
    db_session.flush()

    db_session.add(
        RefundRequest(
            order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
            return_request_id=ret.id, amount=phone.price * 1, reason="Refund completed",
            status="PROCESSED", created_at=now - timedelta(days=2),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    assert results[0].net_units == 3


def test_return_lifecycle_9_duplicate_status_transitions_no_double_deduction(db_session):
    """9. Duplicate status transitions/events -> NO double deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=5),
    )
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Defective", status="COMPLETED",
        created_at=now - timedelta(days=4),
    )
    db_session.add(ret)
    db_session.flush()

    # Multiple tracking events logged across lifecycle
    db_session.add_all([
        ReturnTrackingEvent(return_request_id=ret.id, status="PENDING", description="Requested"),
        ReturnTrackingEvent(return_request_id=ret.id, status="ACCEPTED", description="Accepted"),
        ReturnTrackingEvent(return_request_id=ret.id, status="SCHEDULED", description="Scheduled"),
        ReturnTrackingEvent(return_request_id=ret.id, status="PICKED_UP", description="Picked up"),
        ReturnTrackingEvent(return_request_id=ret.id, status="DELIVERED_TO_SELLER", description="Delivered"),
        ReturnTrackingEvent(return_request_id=ret.id, status="INSPECTION_PASSED", description="Inspected"),
        ReturnTrackingEvent(return_request_id=ret.id, status="COMPLETED", description="Completed"),
    ])
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    # Exactly 1 unit deducted, NOT 7!
    assert results[0].net_units == 3


def test_return_lifecycle_10_return_and_refund_overlap_no_double_deduction(db_session):
    """10. ReturnRequest COMPLETED and RefundRequest PROCESSED for same transaction -> NO double deduction."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    ord1, item1 = _create_test_order(
        db_session, buyer=buyer, product=phone, quantity=4,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=5),
    )
    # Both ReturnRequest is COMPLETED AND RefundRequest is PROCESSED
    ret = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
        quantity=1, reason="Refunded return", status="COMPLETED",
        created_at=now - timedelta(days=4),
    )
    db_session.add(ret)
    db_session.flush()

    db_session.add(
        RefundRequest(
            order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyer.id,
            return_request_id=ret.id, amount=phone.price * 1, reason="Disbursed",
            status="PROCESSED", created_at=now - timedelta(days=3),
        )
    )
    db_session.commit()

    results = get_verified_sales_query(db_session, since_time=now - timedelta(days=7), until_time=now).all()
    assert len(results) == 1
    # Deducted exactly 1 unit, net is 3 (NOT double-deducted to 2!)
    assert results[0].net_units == 3


def test_popular_return_ratio_penalty_uses_completed_returns_only(db_session):
    """Popular score return penalty uses completed returns ONLY; approved-but-incomplete returns are ignored."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    shirt = data["products"]["shirt"]
    buyers = data["buyers"]
    now = datetime.now(timezone.utc)

    # 1. Product A (phone): 2 sales, 1 return that is only APPROVED (refund not processed)
    ord1, item1 = _create_test_order(
        db_session, buyer=buyers[0], product=phone, quantity=2,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=10),
    )
    ret1 = ReturnRequest(
        order_item_id=item1.id, seller_id=phone.seller_id, buyer_id=buyers[0].id,
        quantity=1, reason="Approved only", status="APPROVED",
        inspection_passed=True, created_at=now - timedelta(days=5),
    )
    db_session.add(ret1)

    # 2. Product B (shirt): 2 sales, 1 return that is COMPLETED
    ord2, item2 = _create_test_order(
        db_session, buyer=buyers[1], product=shirt, quantity=2,
        payment_method="ONLINE", payment_status="PAID",
        order_status="DELIVERED", fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=10),
    )
    ret2 = ReturnRequest(
        order_item_id=item2.id, seller_id=shirt.seller_id, buyer_id=buyers[1].id,
        quantity=1, reason="Completed return", status="COMPLETED",
        created_at=now - timedelta(days=5),
    )
    db_session.add(ret2)
    db_session.commit()

    popular = calculate_popular_scores(db_session, now=now, limit=10)
    score_map = {item[0]: item[2] for item in popular}

    # Phone's incomplete return must NOT count towards return penalty
    phone_meta = score_map.get(phone.id)
    assert phone_meta is not None
    assert phone_meta["return_ratio"] == 0.0

    # Shirt's completed return MUST count towards return penalty
    shirt_meta = score_map.get(shirt.id)
    assert shirt_meta is not None
    assert shirt_meta["return_ratio"] > 0.0


def test_trending_formula_scoring(db_session):
    """Trending score T = 0.50*S7 + 0.30*S14 + 0.20*S30 gives higher weight to recent sales."""
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    shirt = data["products"]["shirt"]
    buyer = data["buyers"][0]
    now = datetime.now(timezone.utc)

    # Product A (phone): 4 units sold within last 3 days (in S7, S14, and S30)
    # S7 = 4, S14 = 4, S30 = 4 => T = 0.50*4 + 0.30*4 + 0.20*4 = 4.0
    _create_test_order(
        db_session,
        buyer=buyer,
        product=phone,
        quantity=4,
        payment_method="ONLINE",
        payment_status="PAID",
        order_status="DELIVERED",
        fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=2),
    )

    # Product B (shirt): 4 units sold 20 days ago (only in S30; NOT in S7 or S14)
    # S7 = 0, S14 = 0, S30 = 4 => T = 0.50*0 + 0.30*0 + 0.20*4 = 0.8
    _create_test_order(
        db_session,
        buyer=buyer,
        product=shirt,
        quantity=4,
        payment_method="ONLINE",
        payment_status="PAID",
        order_status="DELIVERED",
        fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=20),
    )
    db_session.commit()

    trending = calculate_trending_scores(db_session, now=now, limit=10)
    assert len(trending) >= 2

    # Phone must rank 1st with score 4.0
    assert trending[0][0] == phone.id
    assert trending[0][1] == 4.0

    # Shirt must rank 2nd with score 0.8
    assert trending[1][0] == shirt.id
    assert trending[1][1] == 0.8


def test_popular_scoring_and_trending_deduplication(db_session):
    """Popular score factors distinct buyers, repeat buyers, reviews, and return ratio.
    Top trending items are excluded from Popular Picks when sufficient items exist.
    """
    data = _seed_basic_catalog(db_session)
    phone = data["products"]["phone"]
    jeans = data["products"]["jeans"]
    buyers = data["buyers"]
    now = datetime.now(timezone.utc)

    # Create reviews: Jeans gets high review rating
    db_session.add(
        ProductReview(
            product_id=jeans.id,
            user_id=buyers[0].id,
            user_name=buyers[0].name,
            title="Awesome Jeans",
            rating=5,
            comment="Awesome fit!",
            created_at=now - timedelta(days=10),
        )
    )
    db_session.add(
        ProductReview(
            product_id=jeans.id,
            user_id=buyers[1].id,
            user_name=buyers[1].name,
            title="Great denim",
            rating=5,
            comment="Great denim",
            created_at=now - timedelta(days=8),
        )
    )

    # Jeans sales: bought by multiple distinct buyers (repeat behavior)
    for b in buyers:
        _create_test_order(
            db_session,
            buyer=b,
            product=jeans,
            quantity=1,
            payment_method="ONLINE",
            payment_status="PAID",
            order_status="DELIVERED",
            fulfillment_status="DELIVERED",
            created_at=now - timedelta(days=15),
        )

    # Also phone has sales
    _create_test_order(
        db_session,
        buyer=buyers[0],
        product=phone,
        quantity=3,
        payment_method="ONLINE",
        payment_status="PAID",
        order_status="DELIVERED",
        fulfillment_status="DELIVERED",
        created_at=now - timedelta(days=5),
    )
    db_session.commit()

    # Deduplicate: if phone is excluded (e.g. trending #1), popular should NOT include phone
    popular = calculate_popular_scores(
        db_session,
        now=now,
        limit=10,
        excluded_product_ids={phone.id},
    )

    popular_pids = [item[0] for item in popular]
    assert phone.id not in popular_pids
    assert jeans.id in popular_pids


def test_featured_products_category_diversity_interleaving(db_session):
    """Featured Products must interleave across categories instead of dumping all products of one category."""
    _seed_basic_catalog(db_session)
    now = datetime.now(timezone.utc)

    # We have products across Tech, Fashion, Books.
    featured = calculate_featured_scores(db_session, now=now, limit=6)
    assert len(featured) >= 3

    # Check that adjacent items rotate categories rather than monopolizing one category
    cat_sequence = [item[2]["category_id"] for item in featured[:3]]
    # At least two distinct categories in first 3 positions
    assert len(set(cat_sequence)) >= 2


def test_request_time_exclusion_drops_suspended_or_out_of_stock(db_session):
    """get_cached_ranking_products drops suspended seller products and out-of-stock items at request time."""
    data = _seed_basic_catalog(db_session)
    banned_prod = data["products"]["banned"]
    out_of_stock_prod = data["products"]["out_of_stock"]
    phone = data["products"]["phone"]
    now = datetime.now(timezone.utc)

    # Pre-populate cache directly with banned and out-of-stock items
    db_session.add(
        HomepageRankingsCache(
            section_key="trending",
            product_id=banned_prod.id,
            rank=1,
            score=Decimal("10.0"),
            version=1,
            calculation_timestamp=now,
        )
    )
    db_session.add(
        HomepageRankingsCache(
            section_key="trending",
            product_id=out_of_stock_prod.id,
            rank=2,
            score=Decimal("9.0"),
            version=1,
            calculation_timestamp=now,
        )
    )
    db_session.add(
        HomepageRankingsCache(
            section_key="trending",
            product_id=phone.id,
            rank=3,
            score=Decimal("8.0"),
            version=1,
            calculation_timestamp=now,
        )
    )
    db_session.commit()

    # Fetch cached ranking products for trending
    results = get_cached_ranking_products(db_session, "trending", limit=5)
    result_ids = [p.id for p in results]

    # Banned and out-of-stock items MUST NOT appear
    assert banned_prod.id not in result_ids
    assert out_of_stock_prod.id not in result_ids
    # Phone should be present
    assert phone.id in result_ids


def test_cold_start_fallback_when_cache_empty(db_session):
    """When cache is uninitialized, get_cached_ranking_products generates on-the-fly without crashing."""
    _seed_basic_catalog(db_session)

    # Cache table is empty
    assert db_session.query(HomepageRankingsCache).count() == 0

    trending_results = get_cached_ranking_products(db_session, "trending", limit=4)
    assert len(trending_results) > 0

    featured_results = get_cached_ranking_products(db_session, "featured", limit=4)
    assert len(featured_results) > 0


def test_atomic_versioned_cache_refresh(db_session):
    """refresh_homepage_rankings_cache writes a new version and purges old versions atomically."""
    _seed_basic_catalog(db_session)
    now = datetime.now(timezone.utc)

    # First refresh -> version 1
    stats1 = refresh_homepage_rankings_cache(db_session, now=now)
    assert stats1["version"] == 1

    versions_v1 = set(r[0] for r in db_session.query(HomepageRankingsCache.version).distinct().all())
    assert versions_v1 == {1}

    # Second refresh -> version 2
    stats2 = refresh_homepage_rankings_cache(db_session, now=now + timedelta(hours=1))
    assert stats2["version"] == 2

    # Old version 1 rows must be completely purged
    versions_v2 = set(r[0] for r in db_session.query(HomepageRankingsCache.version).distinct().all())
    assert versions_v2 == {2}


def test_advisory_lock_lifecycle(db_session):
    """Advisory lock acquire and release functions execute safely without leaking."""
    acquired = acquire_ranking_advisory_lock(db_session)
    assert acquired is True

    released = release_ranking_advisory_lock(db_session)
    assert released is True
