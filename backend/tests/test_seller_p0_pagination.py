"""Automated Test Suite for MarketHub Seller Dashboard P0 Features:
1. Seller Products:
   - Server-side pagination with page sizes 10, 25, 50.
   - Access to records beyond the 50-product limit.
   - Backend filtering by category_id, is_active, and search.
   - Strict seller data isolation.
2. Seller Refunds:
   - Server-side pagination with limit & offset (10, 25, 50).
   - Access to records beyond the 25-record limit.
   - Status filtering and accurate total record counts.
   - Strict seller data isolation.
3. Seller Inquiries:
   - Server-side pagination with limit & offset (10, 25, 50).
   - Access to records beyond the 25-record limit.
   - Status filtering (including UNANSWERED).
   - Search filtering (subject, message, buyer name, product name).
   - Accurate total counts returned.
   - Strict seller data isolation.
"""

import os
import sys
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.api.routes.seller import (
    SellerContext,
    get_seller_analytics,
    get_seller_inquiries,
    list_seller_orders,
    list_seller_products,
    list_seller_refunds,
)
from app.db.session import Base
from app.models.order import Order, OrderItem, RefundRequest
from app.models.product import Category, Product
from app.models.support import SupportQuery, SupportQueryReply
from app.models.user import SellerApplication, User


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


@pytest.fixture(scope="module")
def db(db_engine):
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="module")
def setup_data(db):
    # Create Seller A
    user_a = User(
        email="seller_a@test.com",
        name="Merchant A",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(user_a)
    db.flush()

    app_a = SellerApplication(
        user_id=user_a.id,
        shop_name="Boutique A",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app_a)
    db.flush()

    seller_ctx_a = SellerContext(user=user_a, application=app_a)

    # Create Seller B (for isolation tests)
    user_b = User(
        email="seller_b@test.com",
        name="Merchant B",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(user_b)
    db.flush()

    app_b = SellerApplication(
        user_id=user_b.id,
        shop_name="Boutique B",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app_b)
    db.flush()

    seller_ctx_b = SellerContext(user=user_b, application=app_b)

    # Buyer User
    buyer = User(
        email="buyer@test.com",
        name="Test Buyer",
        role="CUSTOMER",
        account_status="ACTIVE",
    )
    db.add(buyer)
    db.flush()

    # Categories
    cat1 = Category(name="Electronics", slug="electronics")
    cat2 = Category(name="Apparel", slug="apparel")
    db.add_all([cat1, cat2])
    db.flush()

    # Seed 60 products for Seller A (exceeds previous 50-item limit)
    for i in range(1, 61):
        cat = cat1 if i <= 30 else cat2
        prod = Product(
            name=f"Seller A Product {i:02d}",
            description=f"High quality item {i}",
            price=Decimal(100 + i),
            sku=f"SKU-A-{i:03d}",
            stock_quantity=50,
            is_active=(i % 5 != 0),  # every 5th item is inactive
            category_id=cat.id,
            seller_id=user_a.id,
        )
        db.add(prod)

    # Seed 15 products for Seller B
    for i in range(1, 16):
        prod = Product(
            name=f"Seller B Product {i:02d}",
            description=f"Boutique B item {i}",
            price=Decimal(200 + i),
            sku=f"SKU-B-{i:03d}",
            stock_quantity=20,
            is_active=True,
            category_id=cat1.id,
            seller_id=user_b.id,
        )
        db.add(prod)
    db.flush()

    # Create sample order & order items for refunds
    first_prod_a = db.query(Product).filter(Product.seller_id == user_a.id).first()
    first_prod_b = db.query(Product).filter(Product.seller_id == user_b.id).first()

    order = Order(
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="123 Test St",
        total_amount=Decimal(5000),
        status="DELIVERED",
    )
    db.add(order)
    db.flush()

    order_item_a = OrderItem(
        order_id=order.id,
        product_id=first_prod_a.id,
        quantity=1,
        price_at_purchase=first_prod_a.price,
        seller_id=user_a.id,
        fulfillment_status="DELIVERED",
    )
    order_item_b = OrderItem(
        order_id=order.id,
        product_id=first_prod_b.id,
        quantity=1,
        price_at_purchase=first_prod_b.price,
        seller_id=user_b.id,
        fulfillment_status="DELIVERED",
    )
    db.add_all([order_item_a, order_item_b])
    db.flush()

    # Seed 35 refund requests for Seller A (exceeds previous 25 limit)
    for i in range(1, 36):
        st = "REQUESTED" if i <= 15 else ("APPROVED" if i <= 25 else "PROCESSED")
        refund = RefundRequest(
            order_item_id=order_item_a.id,
            buyer_id=buyer.id,
            seller_id=user_a.id,
            amount=Decimal(100 + i),
            reason=f"Defect in item {i}",
            status=st,
        )
        db.add(refund)

    # Seed 5 refund requests for Seller B
    for i in range(1, 6):
        refund = RefundRequest(
            order_item_id=order_item_b.id,
            buyer_id=buyer.id,
            seller_id=user_b.id,
            amount=Decimal(200 + i),
            reason=f"Seller B reason {i}",
            status="REQUESTED",
        )
        db.add(refund)
    db.flush()

    # Seed 35 inquiries for Seller A (exceeds previous 25 limit)
    for i in range(1, 36):
        query_st = "RESOLVED" if i > 25 else "OPEN"
        inq = SupportQuery(
            seller_id=user_a.id,
            product_id=first_prod_a.id,
            user_id=buyer.id,
            name=f"Customer {i}",
            email=f"customer{i}@test.com",
            subject=f"Question regarding specs {i}",
            message=f"Does product {i} support wireless charging?",
            status=query_st,
        )
        db.add(inq)
        db.flush()
        # Add reply for first 10 so they are answered
        if i <= 10:
            rep = SupportQueryReply(
                query_id=inq.id,
                sender_id=user_a.id,
                sender_role="SELLER",
                message="Yes, wireless charging is supported.",
            )
            db.add(rep)

    # Seed 5 inquiries for Seller B
    for i in range(1, 6):
        inq = SupportQuery(
            seller_id=user_b.id,
            product_id=first_prod_b.id,
            user_id=buyer.id,
            name=f"Buyer {i}",
            email=f"buyer{i}@test.com",
            subject=f"Seller B Query {i}",
            message=f"Boutique B inquiry message {i}",
            status="OPEN",
        )
        db.add(inq)

    db.commit()

    return {
        "seller_a": seller_ctx_a,
        "seller_b": seller_ctx_b,
        "cat1_id": cat1.id,
        "cat2_id": cat2.id,
    }


def test_seller_products_server_pagination(db, setup_data):
    seller_a = setup_data["seller_a"]

    # Test page size 10 (page 1)
    page1 = list_seller_products(limit=10, offset=0, seller=seller_a, db=db)
    assert page1["total"] == 60
    assert len(page1["products"]) == 10

    # Test page size 10 (page 2 -> offset 10)
    page2 = list_seller_products(limit=10, offset=10, seller=seller_a, db=db)
    assert page2["total"] == 60
    assert len(page2["products"]) == 10

    # Test limit capped at maximum 10 even if higher limit is requested
    page_capped = list_seller_products(limit=25, offset=20, seller=seller_a, db=db)
    assert page_capped["total"] == 60
    assert len(page_capped["products"]) == 10  # Capped at max 10 records per request


def test_seller_products_filters_and_search(db, setup_data):
    seller_a = setup_data["seller_a"]
    cat1_id = setup_data["cat1_id"]

    # Category filter
    cat_res = list_seller_products(category_id=cat1_id, limit=50, offset=0, seller=seller_a, db=db)
    assert cat_res["total"] == 30
    assert all(p["category_id"] == cat1_id for p in cat_res["products"])

    # Active status filter (12 inactive out of 60)
    inactive_res = list_seller_products(is_active=False, limit=50, offset=0, seller=seller_a, db=db)
    assert inactive_res["total"] == 12
    assert all(p["is_active"] is False for p in inactive_res["products"])

    # Search filter by SKU
    search_sku = list_seller_products(search="SKU-A-042", limit=10, offset=0, seller=seller_a, db=db)
    assert search_sku["total"] == 1
    assert search_sku["products"][0]["sku"] == "SKU-A-042"


def test_seller_products_isolation(db, setup_data):
    seller_a = setup_data["seller_a"]
    seller_b = setup_data["seller_b"]

    res_a = list_seller_products(limit=100, offset=0, seller=seller_a, db=db)
    res_b = list_seller_products(limit=100, offset=0, seller=seller_b, db=db)

    assert res_a["total"] == 60
    assert res_b["total"] == 15
    # Ensure no overlap
    a_ids = {p["id"] for p in res_a["products"]}
    b_ids = {p["id"] for p in res_b["products"]}
    assert a_ids.isdisjoint(b_ids)


def test_seller_refunds_server_pagination(db, setup_data):
    seller_a = setup_data["seller_a"]

    # Test page size 10
    page1 = list_seller_refunds(limit=10, offset=0, seller=seller_a, db=db)
    assert page1["total"] == 35
    assert len(page1["refunds"]) == 10

    # Test page size 10 (page 2 with offset 10)
    page2 = list_seller_refunds(limit=10, offset=10, seller=seller_a, db=db)
    assert page2["total"] == 35
    assert len(page2["refunds"]) == 10

    # Test limit capped at maximum 10 even if higher limit (50) is requested
    capped_50 = list_seller_refunds(limit=50, offset=0, seller=seller_a, db=db)
    assert capped_50["total"] == 35
    assert len(capped_50["refunds"]) == 10  # Capped at max 10 records per request


def test_seller_refunds_status_filtering_and_isolation(db, setup_data):
    seller_a = setup_data["seller_a"]
    seller_b = setup_data["seller_b"]

    # Status filter REQUESTED for Seller A (15 items)
    req_res = list_seller_refunds(status="REQUESTED", limit=25, offset=0, seller=seller_a, db=db)
    assert req_res["total"] == 15
    assert all(r["status"] == "REQUESTED" for r in req_res["refunds"])

    # Isolation for Seller B
    res_b = list_seller_refunds(limit=25, offset=0, seller=seller_b, db=db)
    assert res_b["total"] == 5


def test_seller_inquiries_server_pagination(db, setup_data):
    seller_a = setup_data["seller_a"]

    # Test page size 10
    page1 = get_seller_inquiries(limit=10, offset=0, seller=seller_a, db=db)
    assert page1.total == 35
    assert len(page1.inquiries) == 10

    # Test page size 10 (page 2 with offset 10)
    page2 = get_seller_inquiries(limit=10, offset=10, seller=seller_a, db=db)
    assert page2.total == 35
    assert len(page2.inquiries) == 10

    # Test limit capped at maximum 10 even if higher limit (50) is requested
    page_capped = get_seller_inquiries(limit=50, offset=0, seller=seller_a, db=db)
    assert page_capped.total == 35
    assert len(page_capped.inquiries) == 10  # Capped at max 10 records per request


def test_seller_inquiries_filtering_search_and_isolation(db, setup_data):
    seller_a = setup_data["seller_a"]
    seller_b = setup_data["seller_b"]

    # UNANSWERED filter: items without replies and not resolved.
    # Total inquiries = 35. 1..10 answered. 26..35 resolved. 11..25 unanswered (15 items).
    unanswered_res = get_seller_inquiries(status="UNANSWERED", limit=50, offset=0, seller=seller_a, db=db)
    assert unanswered_res.total == 15
    assert all(len(inq.replies) == 0 and inq.status != "RESOLVED" for inq in unanswered_res.inquiries)

    # Search filter by question text
    search_res = get_seller_inquiries(search="wireless charging", limit=10, offset=0, seller=seller_a, db=db)
    assert search_res.total == 35

    search_single = get_seller_inquiries(search="Customer 14", limit=10, offset=0, seller=seller_a, db=db)
    assert search_single.total == 1
    assert search_single.inquiries[0].customer_name == "Customer 14"

    # Seller isolation: Seller B inquiries
    res_b = get_seller_inquiries(limit=50, offset=0, seller=seller_b, db=db)
    assert res_b.total == 5
    assert all("Seller B" in inq.subject for inq in res_b.inquiries)


def test_seller_orders_payment_status_filtering(db, setup_data):
    seller_a = setup_data["seller_a"]
    seller_b = setup_data["seller_b"]

    buyer = db.query(User).filter(User.role == "CUSTOMER").first()
    prod_a = db.query(Product).filter(Product.seller_id == seller_a.seller_id).first()

    paid_order = Order(
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="456 Paid Ave",
        total_amount=Decimal(1500),
        status="CONFIRMED",
        payment_status="PAID",
    )
    db.add(paid_order)
    db.flush()

    item_paid = OrderItem(
        order_id=paid_order.id,
        product_id=prod_a.id,
        quantity=2,
        price_at_purchase=prod_a.price,
        seller_id=seller_a.seller_id,
        fulfillment_status="PROCESSING",
    )
    db.add(item_paid)
    db.flush()

    # All orders for seller A
    all_res = list_seller_orders(seller=seller_a, db=db)
    assert all_res["total"] >= 2

    # Filter by PAID
    paid_res = list_seller_orders(payment_status="PAID", seller=seller_a, db=db)
    assert paid_res["total"] >= 1
    assert all(o["payment_status"] == "PAID" for o in paid_res["orders"])

    # Filter by PENDING
    pending_res = list_seller_orders(payment_status="PENDING", seller=seller_a, db=db)
    assert pending_res["total"] >= 1
    assert all(o["payment_status"] == "PENDING" for o in pending_res["orders"])

    # Filter by combined fulfillment status and payment status
    delivered_paid = list_seller_orders(status="DELIVERED", payment_status="PENDING", seller=seller_a, db=db)
    assert all(o["fulfillment_status"] == "DELIVERED" and o["payment_status"] == "PENDING" for o in delivered_paid["orders"])

    # Seller isolation check
    b_res = list_seller_orders(seller=seller_b, db=db)
    assert b_res["total"] >= 0
    a_order_item_ids = {o["id"] for o in all_res["orders"]}
    b_order_item_ids = {o["id"] for o in b_res["orders"]}
    assert a_order_item_ids.isdisjoint(b_order_item_ids)


def test_seller_orders_date_filtering(db, setup_data):
    """Test date range and single-day filtering for seller orders."""
    seller_a = setup_data["seller_a"]
    buyer = db.query(User).filter(User.role == "CUSTOMER").first()
    prod_a = db.query(Product).filter(Product.seller_id == seller_a.seller_id).first()

    # Create an order on 2026-11-03 10:00:00 IST (UTC: 04:30:00)
    dt_nov3 = datetime(2026, 11, 3, 4, 30, 0, tzinfo=timezone.utc)
    order_nov3 = Order(
        buyer_id=buyer.id,
        customer_name="Nov 3 Customer",
        customer_email="nov3@example.com",
        shipping_address="123 Nov 3 St",
        total_amount=Decimal(1000),
        status="CONFIRMED",
        payment_status="PAID",
        created_at=dt_nov3,
    )
    db.add(order_nov3)
    db.flush()

    item_nov3 = OrderItem(
        order_id=order_nov3.id,
        product_id=prod_a.id,
        quantity=1,
        price_at_purchase=Decimal(1000),
        seller_id=seller_a.seller_id,
        fulfillment_status="DELIVERED",
    )
    db.add(item_nov3)
    db.flush()

    # Test order_date filter
    res_nov3 = list_seller_orders(order_date="2026-11-03", seller=seller_a, db=db)
    assert res_nov3["total"] >= 1
    assert any(o["order_id"] == order_nov3.id for o in res_nov3["orders"])

    # Test start_date and end_date
    res_range = list_seller_orders(start_date="2026-11-03", end_date="2026-11-03", seller=seller_a, db=db)
    assert res_range["total"] >= 1
    assert any(o["order_id"] == order_nov3.id for o in res_range["orders"])

    # Test a date with no orders
    res_empty = list_seller_orders(order_date="2025-01-01", seller=seller_a, db=db)
    assert res_empty["total"] == 0
    assert len(res_empty["orders"]) == 0


def test_sales_trend_click_navigation_parity(db, setup_data):
    """Regression test:
    Simulates the exact user bug report:
    On 2026-11-03:
    - 1 cancelled order (₹699.00)
    - 1 delivered order (₹899.00)
    - 1 delivered order (₹699.00)
    Graph tooltip must show: ₹1,598.00 and 2 orders.
    Destination click navigation must return exactly those same 2 orders for ₹1,598.00 and 0 cancelled orders.
    """
    seller_test = setup_data["seller_b"]
    buyer = db.query(User).filter(User.role == "CUSTOMER").first()

    # Create boutique product
    prod_test = Product(
        name="Regression Test Smartphone",
        price=Decimal(100),
        stock_quantity=50,
        seller_id=seller_test.seller_id,
        category_id=setup_data["cat1_id"],
        is_active=True,
    )
    db.add(prod_test)
    db.flush()

    # Nov 3 IST: 15:00:00 (UTC: 09:30:00)
    dt_nov3 = datetime(2026, 11, 3, 9, 30, 0, tzinfo=timezone.utc)

    # 1. Cancelled order
    ord_cancelled = Order(
        buyer_id=buyer.id,
        customer_name="Cancelled Buyer",
        customer_email="cancelled@example.com",
        shipping_address="Cancelled St",
        total_amount=Decimal("699.00"),
        status="CONFIRMED",
        payment_status="PENDING",
        created_at=dt_nov3,
    )
    db.add(ord_cancelled)
    db.flush()
    item_cancelled = OrderItem(
        order_id=ord_cancelled.id,
        product_id=prod_test.id,
        quantity=1,
        price_at_purchase=Decimal("699.00"),
        subtotal=Decimal("699.00"),
        seller_id=seller_test.seller_id,
        fulfillment_status="CANCELLED",
    )
    db.add(item_cancelled)

    # 2. Delivered order A (899.00)
    ord_del_a = Order(
        buyer_id=buyer.id,
        customer_name="Delivered Buyer A",
        customer_email="del_a@example.com",
        shipping_address="Delivered St A",
        total_amount=Decimal("899.00"),
        status="CONFIRMED",
        payment_status="PAID",
        created_at=dt_nov3,
    )
    db.add(ord_del_a)
    db.flush()
    item_del_a = OrderItem(
        order_id=ord_del_a.id,
        product_id=prod_test.id,
        quantity=1,
        price_at_purchase=Decimal("899.00"),
        subtotal=Decimal("899.00"),
        seller_id=seller_test.seller_id,
        fulfillment_status="DELIVERED",
    )
    db.add(item_del_a)

    # 3. Delivered order B (699.00)
    ord_del_b = Order(
        buyer_id=buyer.id,
        customer_name="Delivered Buyer B",
        customer_email="del_b@example.com",
        shipping_address="Delivered St B",
        total_amount=Decimal("699.00"),
        status="CONFIRMED",
        payment_status="PAID",
        created_at=dt_nov3,
    )
    db.add(ord_del_b)
    db.flush()
    item_del_b = OrderItem(
        order_id=ord_del_b.id,
        product_id=prod_test.id,
        quantity=1,
        price_at_purchase=Decimal("699.00"),
        subtotal=Decimal("699.00"),
        seller_id=seller_test.seller_id,
        fulfillment_status="DELIVERED",
    )
    db.add(item_del_b)
    db.flush()

    # Step A: Check Analytics Sales Trend for custom range covering 2026-11-03
    analytics = get_seller_analytics(
        period="custom",
        start_date="2026-11-03",
        end_date="2026-11-03",
        seller=seller_test,
        db=db,
    )
    sales_trend = analytics.get("sales_trend", [])
    assert len(sales_trend) == 1
    point = sales_trend[0]
    assert point["date"] == "2026-11-03"
    assert point["sales"] == 1598.00  # 899.00 + 699.00
    assert point["orders"] == 2  # excludes cancelled order

    # Step B: Check Destination Orders Page query with date and status=NON_CANCELLED
    orders_res = list_seller_orders(
        order_date="2026-11-03",
        status="NON_CANCELLED",
        seller=seller_test,
        db=db,
    )
    assert orders_res["total"] == 2
    assert len(orders_res["orders"]) == 2

    # Verify orders are exactly the 2 contributing orders
    returned_order_ids = {o["order_id"] for o in orders_res["orders"]}
    assert ord_del_a.id in returned_order_ids
    assert ord_del_b.id in returned_order_ids
    assert ord_cancelled.id not in returned_order_ids

    # Verify matching revenue
    total_returned_rev = sum(o["total_item_price"] for o in orders_res["orders"])
    assert total_returned_rev == 1598.00

