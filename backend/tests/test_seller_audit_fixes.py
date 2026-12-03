"""Comprehensive Regression Test Suite for MarketHub Seller Dashboard Audit Fixes:
1. P0: Sales Trend Bar Click & Orders Filtering
   - Order #24: Rs 899 DELIVERED (included)
   - Order #27: Rs 699 DELIVERED (included)
   - Order #10: Rs 699 CANCELLED (excluded)
   - Regression verification: Exactly 2 orders, Rs 1,598 total on 2026-11-03.
   - NON_CANCELLED status filter accurately retrieves both delivered orders and excludes cancelled.
2. P0: Reviews Rating Distribution Across Pages
   - 15 reviews across multiple ratings (5, 4, 3, 2, 1 stars).
   - Verifies summary average_rating and rating_distribution persist across page 1 and page 2.
   - Verifies rating filter filters reviews list while keeping full summary intact.
3. P2: Gross Sales MTD vs All-Time
   - Previous month order -> counted in all-time, excluded from MTD.
   - Current month order -> counted in both.
   - Verified against Asia/Kolkata timezone boundaries.
"""

import sys
import os
import pytest
from datetime import datetime, timezone, timedelta, date
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.db.session import Base
from app.models.user import User, SellerApplication
from app.models.product import Category, Product, ProductReview
from app.models.order import Order, OrderItem
from app.api.routes.seller import (
    SellerContext,
    list_seller_orders,
    get_seller_analytics,
    get_seller_overview_stats,
    get_seller_reviews,
    get_kolkata_today,
    KOLKATA_TZ,
)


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
    Session = sessionmaker(bind=db_engine)
    session = Session()
    yield session
    session.close()


@pytest.fixture(scope="module")
def test_seller(db):
    seller_user = User(
        email="auditseller@example.com",
        name="Merchant Audit",
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(seller_user)
    db.commit()
    db.refresh(seller_user)

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Audit Fix Shop",
        status="APPROVED",
    )
    db.add(app)
    db.commit()
    db.refresh(app)

    return SellerContext(user=seller_user, application=app)


@pytest.fixture(scope="module")
def test_category(db):
    cat = Category(name="Electronics", slug="electronics")
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return cat


def test_sales_trend_bar_click_regression(db, test_seller, test_category):
    """Verify regression scenario for 2026-11-03:
    Order #10: CANCELLED (excluded)
    Order #24: DELIVERED (included)
    Order #27: DELIVERED (included)
    Expected in Sales Trend and list_seller_orders: exactly 2 orders, Rs 1598.00.
    """
    prod1 = Product(
        seller_id=test_seller.seller_id,
        category_id=test_category.id,
        name="Regression Item A",
        price=Decimal("899.00"),
        stock_quantity=50,
        is_active=True,
    )
    prod2 = Product(
        seller_id=test_seller.seller_id,
        category_id=test_category.id,
        name="Regression Item B",
        price=Decimal("699.00"),
        stock_quantity=50,
        is_active=True,
    )
    db.add_all([prod1, prod2])
    db.commit()
    db.refresh(prod1)
    db.refresh(prod2)

    today_kolkata = get_kolkata_today()
    mtd_day = today_kolkata.replace(day=1)
    mtd_date_str = mtd_day.strftime("%Y-%m-%d")
    target_dt = datetime(mtd_day.year, mtd_day.month, mtd_day.day, 12, 30, 0, tzinfo=KOLKATA_TZ).astimezone(timezone.utc)

    # Order #10: CANCELLED
    ord10 = Order(
        buyer_id=test_seller.seller_id,
        customer_name="Customer 10",
        customer_email="c10@example.com",
        shipping_address="123 Test Road",
        order_number="ORD-AUDIT-10",
        total_amount=Decimal("699.00"),
        payment_status="PAID",
        status="CANCELLED",
        created_at=target_dt,
    )
    db.add(ord10)
    db.commit()
    db.refresh(ord10)

    item10 = OrderItem(
        order_id=ord10.id,
        product_id=prod2.id,
        seller_id=test_seller.seller_id,
        quantity=1,
        price_at_purchase=Decimal("699.00"),
        subtotal=Decimal("699.00"),
        fulfillment_status="CANCELLED",
    )
    db.add(item10)

    # Order #24: DELIVERED (Rs 899)
    ord24 = Order(
        buyer_id=test_seller.seller_id,
        customer_name="Customer 24",
        customer_email="c24@example.com",
        shipping_address="123 Test Road",
        order_number="ORD-AUDIT-24",
        total_amount=Decimal("899.00"),
        payment_status="PAID",
        status="DELIVERED",
        created_at=target_dt + timedelta(minutes=10),
    )
    db.add(ord24)
    db.commit()
    db.refresh(ord24)

    item24 = OrderItem(
        order_id=ord24.id,
        product_id=prod1.id,
        seller_id=test_seller.seller_id,
        quantity=1,
        price_at_purchase=Decimal("899.00"),
        subtotal=Decimal("899.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item24)

    # Order #27: DELIVERED (Rs 699)
    ord27 = Order(
        buyer_id=test_seller.seller_id,
        customer_name="Customer 27",
        customer_email="c27@example.com",
        shipping_address="123 Test Road",
        order_number="ORD-AUDIT-27",
        total_amount=Decimal("699.00"),
        payment_status="PAID",
        status="DELIVERED",
        created_at=target_dt + timedelta(minutes=30),
    )
    db.add(ord27)
    db.commit()
    db.refresh(ord27)

    item27 = OrderItem(
        order_id=ord27.id,
        product_id=prod2.id,
        seller_id=test_seller.seller_id,
        quantity=1,
        price_at_purchase=Decimal("699.00"),
        subtotal=Decimal("699.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item27)
    db.commit()

    # 1. Verify get_seller_analytics for 2026-11-03
    analytics = get_seller_analytics(
        period="custom",
        start_date=mtd_date_str,
        end_date=mtd_date_str,
        seller=test_seller,
        db=db,
    )
    assert analytics["total_orders"] == 2
    assert analytics["gross_sales"] == 1598.0
    assert analytics["delivered_orders"] == 2

    trend = analytics["sales_trend"]
    assert len(trend) == 1
    assert trend[0]["date"] == mtd_date_str
    assert trend[0]["sales"] == 1598.0
    assert trend[0]["orders"] == 2

    # 2. Verify list_seller_orders with NON_CANCELLED and order_date=mtd_date_str
    paged_orders = list_seller_orders(
        status="NON_CANCELLED",
        order_date=mtd_date_str,
        limit=50,
        offset=0,
        seller=test_seller,
        db=db,
    )
    assert paged_orders["total"] == 2
    returned_order_ids = {o["order_id"] for o in paged_orders["orders"]}
    assert returned_order_ids == {ord24.id, ord27.id}
    assert ord10.id not in returned_order_ids


def test_reviews_rating_distribution_across_pages(db, test_seller, test_category):
    """Verify that get_seller_reviews returns store-wide summary metrics
    independent of pagination offset or rating filters.
    """
    prod = Product(
        seller_id=test_seller.seller_id,
        category_id=test_category.id,
        name="Review Test Product",
        price=Decimal("499.00"),
        stock_quantity=100,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Create 15 reviews:
    # 5 with 5 stars, 4 with 4 stars, 3 with 3 stars, 2 with 2 stars, 1 with 1 star
    # Total = 15, Average = (25 + 16 + 9 + 4 + 1) / 15 = 55 / 15 = 3.67 -> 3.7
    star_distribution = [5] * 5 + [4] * 4 + [3] * 3 + [2] * 2 + [1] * 1
    for i, rating in enumerate(star_distribution):
        r = ProductReview(
            product_id=prod.id,
            user_id=100 + i,
            user_name=f"Customer {i+1}",
            rating=rating,
            title=f"Review #{i+1}",
            comment="Detailed product review feedback text",
            verified_purchase=True,
            helpful_count=0,
        )
        db.add(r)
    db.commit()

    # 1. Page 1 (limit=5, offset=0)
    page1 = get_seller_reviews(
        rating=None,
        search=None,
        limit=5,
        offset=0,
        seller=test_seller,
        db=db,
    )
    assert page1["total"] == 15
    assert len(page1["reviews"]) == 5
    assert "summary" in page1
    assert page1["summary"]["total_reviews"] == 15
    assert page1["summary"]["average_rating"] == 3.7

    dist1 = {d["stars"]: d["count"] for d in page1["summary"]["rating_distribution"]}
    assert dist1[5] == 5
    assert dist1[4] == 4
    assert dist1[3] == 3
    assert dist1[2] == 2
    assert dist1[1] == 1

    # 2. Page 2 (limit=5, offset=5)
    page2 = get_seller_reviews(
        rating=None,
        search=None,
        limit=5,
        offset=5,
        seller=test_seller,
        db=db,
    )
    assert page2["total"] == 15
    assert len(page2["reviews"]) == 5
    # Summary must be identical to page 1
    assert page2["summary"]["total_reviews"] == 15
    assert page2["summary"]["average_rating"] == 3.7
    dist2 = {d["stars"]: d["count"] for d in page2["summary"]["rating_distribution"]}
    assert dist2 == dist1

    # 3. Rating filter (rating=5, limit=5, offset=0)
    filter5 = get_seller_reviews(
        rating=5,
        search=None,
        limit=5,
        offset=0,
        seller=test_seller,
        db=db,
    )
    # The returned reviews are filtered to 5 stars
    assert filter5["total"] == 5
    assert len(filter5["reviews"]) == 5
    assert all(r["rating"] == 5 for r in filter5["reviews"])
    # The summary STILL reflects all 15 reviews
    assert filter5["summary"]["total_reviews"] == 15
    assert filter5["summary"]["average_rating"] == 3.7


def test_gross_sales_mtd_vs_all_time(db, test_seller, test_category):
    """Verify that get_seller_overview_stats computes genuine Month-To-Date (MTD)
    in Asia/Kolkata timezone, while preserving all-time sales.
    """
    prod = Product(
        seller_id=test_seller.seller_id,
        category_id=test_category.id,
        name="MTD Test Product",
        price=Decimal("1000.00"),
        stock_quantity=100,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    today_kolkata = get_kolkata_today()

    # 1. Order in previous month (e.g. 60 days ago)
    past_date = today_kolkata - timedelta(days=60)
    past_dt = datetime(past_date.year, past_date.month, 15, 10, 0, 0, tzinfo=KOLKATA_TZ).astimezone(timezone.utc)

    past_order = Order(
        buyer_id=test_seller.seller_id,
        customer_name="Past Customer",
        customer_email="past@example.com",
        shipping_address="Past Address",
        order_number="ORD-PAST-MONTH",
        total_amount=Decimal("2000.00"),
        payment_status="PAID",
        status="DELIVERED",
        created_at=past_dt,
    )
    db.add(past_order)
    db.commit()
    db.refresh(past_order)

    past_item = OrderItem(
        order_id=past_order.id,
        product_id=prod.id,
        seller_id=test_seller.seller_id,
        quantity=2,
        price_at_purchase=Decimal("1000.00"),
        subtotal=Decimal("2000.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(past_item)

    # 2. Order in current month (today)
    current_dt = datetime.now(timezone.utc)
    current_order = Order(
        buyer_id=test_seller.seller_id,
        customer_name="Current Customer",
        customer_email="current@example.com",
        shipping_address="Current Address",
        order_number="ORD-CURRENT-MONTH",
        total_amount=Decimal("1000.00"),
        payment_status="PAID",
        status="DELIVERED",
        created_at=current_dt,
    )
    db.add(current_order)
    db.commit()
    db.refresh(current_order)

    current_item = OrderItem(
        order_id=current_order.id,
        product_id=prod.id,
        seller_id=test_seller.seller_id,
        quantity=1,
        price_at_purchase=Decimal("1000.00"),
        subtotal=Decimal("1000.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(current_item)
    db.commit()

    stats = get_seller_overview_stats(seller=test_seller, db=db)

    # gross_sales_all_time must include both past (2000) and current month orders (1598 + 1000) = 4598.00
    assert stats.gross_sales_all_time == Decimal("4598.00")
    # gross_sales_mtd must include November orders (1598 + 1000) and EXCLUDE past month (2000)
    assert stats.gross_sales_mtd == Decimal("2598.00")
    # gross_sales on the MTD card displays the MTD amount
    assert stats.gross_sales == Decimal("2598.00")
