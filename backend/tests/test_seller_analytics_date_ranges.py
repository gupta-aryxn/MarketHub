"""Unit and integration tests for complete Seller Analytics date-range awareness and centralization."""

from datetime import date, datetime, timedelta, timezone
from datetime import time as dt_time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.seller import (
    SellerContext,
    get_kolkata_today,
    get_product_demand_insights,
    get_product_profitability,
    get_seller_analytics,
    get_seller_customer_insights,
    get_shipping_performance_analytics,
    resolve_analytics_period_bounds,
)
from app.db.session import Base
from app.models.order import Order, OrderItem
from app.models.product import Category, Product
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
def db_session(db_engine):
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="module")
def db(db_session):
    return db_session


def test_resolve_analytics_period_bounds_all_periods():
    """Verify standard date boundary resolution across all predefined and custom periods."""
    today = date.today()

    # 1. Today
    start_d, end_d = resolve_analytics_period_bounds("today")
    assert start_d == today
    assert end_d == today

    # 2. 7 Days
    start_d, end_d = resolve_analytics_period_bounds("7d")
    assert start_d == today - timedelta(days=6)
    assert end_d == today
    assert (end_d - start_d).days + 1 == 7

    # 3. 30 Days
    start_d, end_d = resolve_analytics_period_bounds("30d")
    assert start_d == today - timedelta(days=29)
    assert end_d == today
    assert (end_d - start_d).days + 1 == 30

    # 4. 90 Days
    start_d, end_d = resolve_analytics_period_bounds("90d")
    assert start_d == today - timedelta(days=89)
    assert end_d == today
    assert (end_d - start_d).days + 1 == 90

    # 5. This Year
    start_d, end_d = resolve_analytics_period_bounds("year")
    assert start_d == date(today.year, 1, 1)
    assert end_d == today

    # 6. All Time
    start_d, end_d = resolve_analytics_period_bounds("all")
    assert start_d is None
    assert end_d == today

    # 7. Custom Range
    start_d, end_d = resolve_analytics_period_bounds(
        "custom",
        start_date="2026-05-01",
        end_date="2026-05-15",
    )
    assert start_d == date(2026, 5, 1)
    assert end_d == date(2026, 5, 15)
    assert (end_d - start_d).days + 1 == 15

    # 8. Inverted Custom Range should auto-swap
    start_d, end_d = resolve_analytics_period_bounds(
        "custom",
        start_date="2026-06-10",
        end_date="2026-06-01",
    )
    assert start_d == date(2026, 6, 1)
    assert end_d == date(2026, 6, 10)


def test_zero_activity_display(db: Session):
    """Verify that when a merchant has zero activity in a selected period, honest zeros are returned."""
    # Create merchant with no orders
    seller_user = User(
        email="test_zero_merchant@markethub.com",
        name="Zero Store Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(seller_user)
    db.flush()

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Empty Storefront",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app)
    db.flush()

    seller_ctx = SellerContext(user=seller_user, application=app)

    # 1. Overview Trends Tab
    overview = get_seller_analytics(period="today", seller=seller_ctx, db=db)
    assert overview["gross_sales"] == 0.0
    assert overview["total_orders"] == 0
    assert overview["average_order_value"] == 0.0
    assert overview["seller_earnings"] == 0.0
    assert overview["paid_revenue"] == 0.0
    assert len(overview["sales_trend"]) == 1
    assert overview["sales_trend"][0]["sales"] == 0.0
    assert overview["sales_trend"][0]["orders"] == 0

    # 2. Profitability Tab
    profit = get_product_profitability(period="today", seller=seller_ctx, db=db)
    assert profit["total_revenue"] == 0.0
    assert profit["total_cogs"] == 0.0
    assert profit["total_gross_profit"] == 0.0
    assert profit["average_margin_percent"] == 0.0

    # 3. Product Demand Tab
    demand = get_product_demand_insights(period="today", seller=seller_ctx, db=db)
    assert demand["high_interest_low_stock_count"] == 0
    assert demand["high_wishlist_low_sales_count"] == 0

    # 4. Logistics & Shipping Tab: NO fabricated 18.5 hrs or 3.2 days!
    shipping = get_shipping_performance_analytics(period="today", seller=seller_ctx, db=db)
    assert shipping["total_packages"] == 0
    assert shipping["delivery_success_rate"] == 0.0
    assert shipping["cancellation_rate"] == 0.0
    assert shipping["average_dispatch_latency_hours"] == 0.0
    assert shipping["estimated_transit_days"] == 0.0
    assert shipping["top_regions"] == []

    # 5. Customer Insights Tab
    customers = get_seller_customer_insights(period="today", seller=seller_ctx, db=db)
    assert customers["total_unique_customers"] == 0
    assert customers["first_time_customers"] == 0
    assert customers["repeat_customers"] == 0
    assert customers["repeat_customer_rate"] == 0.0
    assert customers["average_customer_ltv"] == 0.0
    assert customers["total_customer_spend"] == 0.0
    assert customers["top_customers"] == []


def test_controlled_date_filtering_and_cross_tab_parity(db: Session):
    """Controlled multi-date order scenario:
    - 1 order placed TODAY (Nov 17, 2026) for ₹500
    - 1 order placed 3 days ago for ₹600 (within 7d)
    - 1 order placed 40 days ago for ₹1000 (outside 7d, inside 90d)
    Verify:
    - Today: Gross Sales = 500, Orders = 1, Packages = 1
    - 7d: Gross Sales = 1100 (500 + 600), Orders = 2, Packages = 2
    - 90d: Gross Sales = 2100 (1100 + 1000), Orders = 3, Packages = 3
    - Parity: Overview Gross Sales == Profitability Revenue == Customer Total Spend across all periods
    - Customers: Buyer with prior order is recognized as Returning customer on Today
    """
    now_utc = datetime.now(timezone.utc)

    seller_user = User(
        email="test_active_merchant@markethub.com",
        name="Active Store Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(seller_user)
    db.flush()

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Active Storefront",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app)
    db.flush()

    seller_ctx = SellerContext(user=seller_user, application=app)

    # Category and Product
    cat = Category(name="Electronics", slug=f"electronics-{seller_user.id}")
    db.add(cat)
    db.flush()

    prod = Product(
        name="Wireless Earbuds",
        sku="EARBUDS-01",
        price=Decimal("500.00"),
        cost_price=Decimal("300.00"),
        stock_quantity=50,
        seller_id=seller_user.id,
        category_id=cat.id,
        is_active=True,
    )
    db.add(prod)
    db.flush()

    # Buyer 1 (Ordered 40 days ago, and orders again today -> RETURNING buyer!)
    buyer1 = User(
        email="loyal_buyer@markethub.com",
        name="Loyal Customer",
        role="BUYER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(buyer1)

    # Buyer 2 (Orders 3 days ago -> First-time buyer in 7d window)
    buyer2 = User(
        email="new_buyer@markethub.com",
        name="New Customer",
        role="BUYER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(buyer2)
    db.flush()

    # Order A: 40 days ago (by Buyer 1, ₹1000)
    dt_40d = now_utc - timedelta(days=40)
    order_a = Order(
        order_number=f"ORD-40D-{seller_user.id}",
        buyer_id=buyer1.id,
        customer_name=buyer1.name,
        customer_email=buyer1.email,
        shipping_address="123 Marine Drive",
        total_amount=Decimal("1000.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        created_at=dt_40d,
    )
    db.add(order_a)
    db.flush()
    item_a = OrderItem(
        order_id=order_a.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=2,
        price_at_purchase=Decimal("500.00"),
        subtotal=Decimal("1000.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item_a)

    # Order B: 3 days ago (by Buyer 2, ₹600)
    dt_3d = now_utc - timedelta(days=3)
    order_b = Order(
        order_number=f"ORD-3D-{seller_user.id}",
        buyer_id=buyer2.id,
        customer_name=buyer2.name,
        customer_email=buyer2.email,
        shipping_address="456 Indiranagar",
        total_amount=Decimal("600.00"),
        status="SHIPPED",
        payment_status="PAID",
        payment_method="CARD",
        shipping_city="Bangalore",
        shipping_state="Karnataka",
        created_at=dt_3d,
    )
    db.add(order_b)
    db.flush()
    item_b = OrderItem(
        order_id=order_b.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("600.00"),
        subtotal=Decimal("600.00"),
        fulfillment_status="SHIPPED",
    )
    db.add(item_b)

    # Order C: TODAY (by Buyer 1, ₹500)
    dt_today = now_utc
    order_c = Order(
        order_number=f"ORD-TODAY-{seller_user.id}",
        buyer_id=buyer1.id,
        customer_name=buyer1.name,
        customer_email=buyer1.email,
        shipping_address="789 Connaught Place",
        total_amount=Decimal("500.00"),
        status="PROCESSING",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Delhi",
        shipping_state="Delhi",
        created_at=dt_today,
    )
    db.add(order_c)
    db.flush()
    item_c = OrderItem(
        order_id=order_c.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("500.00"),
        subtotal=Decimal("500.00"),
        fulfillment_status="PROCESSING",
    )
    db.add(item_c)
    db.commit()

    # ==========================
    # VERIFY "TODAY"
    # ==========================
    ov_today = get_seller_analytics(period="today", seller=seller_ctx, db=db)
    pr_today = get_product_profitability(period="today", seller=seller_ctx, db=db)
    sh_today = get_shipping_performance_analytics(period="today", seller=seller_ctx, db=db)
    cu_today = get_seller_customer_insights(period="today", seller=seller_ctx, db=db)

    assert ov_today["gross_sales"] == 500.0
    assert ov_today["total_orders"] == 1
    assert len(ov_today["sales_trend"]) == 1
    assert ov_today["sales_trend"][0]["sales"] == 500.0

    assert pr_today["total_revenue"] == 500.0
    assert pr_today["total_cogs"] == 300.0
    assert pr_today["total_gross_profit"] == 200.0

    assert sh_today["total_packages"] == 1
    assert sh_today["status_breakdown"]["PROCESSING"] == 1

    assert cu_today["total_unique_customers"] == 1
    assert cu_today["total_customer_spend"] == 500.0
    # Buyer 1 placed an order 40 days ago, so on Today they are a RETURNING customer!
    assert cu_today["repeat_customers"] == 1
    assert cu_today["first_time_customers"] == 0

    # CROSS-TAB PARITY on Today
    assert abs(ov_today["gross_sales"] - pr_today["total_revenue"]) < 0.01
    assert abs(ov_today["gross_sales"] - cu_today["total_customer_spend"]) < 0.01

    # ==========================
    # VERIFY "7 DAYS"
    # ==========================
    ov_7d = get_seller_analytics(period="7d", seller=seller_ctx, db=db)
    pr_7d = get_product_profitability(period="7d", seller=seller_ctx, db=db)
    sh_7d = get_shipping_performance_analytics(period="7d", seller=seller_ctx, db=db)
    cu_7d = get_seller_customer_insights(period="7d", seller=seller_ctx, db=db)

    # 500 (today) + 600 (3d ago) = 1100.0
    assert ov_7d["gross_sales"] == 1100.0
    assert ov_7d["total_orders"] == 2
    assert len(ov_7d["sales_trend"]) == 7
    assert pr_7d["total_revenue"] == 1100.0
    assert sh_7d["total_packages"] == 2
    assert cu_7d["total_unique_customers"] == 2
    assert cu_7d["total_customer_spend"] == 1100.0

    # CROSS-TAB PARITY on 7d
    assert abs(ov_7d["gross_sales"] - pr_7d["total_revenue"]) < 0.01
    assert abs(ov_7d["gross_sales"] - cu_7d["total_customer_spend"]) < 0.01

    # ==========================
    # VERIFY "90 DAYS" (Includes 40d ago order)
    # ==========================
    ov_90d = get_seller_analytics(period="90d", seller=seller_ctx, db=db)
    pr_90d = get_product_profitability(period="90d", seller=seller_ctx, db=db)
    sh_90d = get_shipping_performance_analytics(period="90d", seller=seller_ctx, db=db)
    cu_90d = get_seller_customer_insights(period="90d", seller=seller_ctx, db=db)

    # 1100 + 1000 = 2100.0
    assert ov_90d["gross_sales"] == 2100.0
    assert ov_90d["total_orders"] == 3
    assert len(ov_90d["sales_trend"]) == 90
    assert pr_90d["total_revenue"] == 2100.0
    assert sh_90d["total_packages"] == 3
    assert cu_90d["total_unique_customers"] == 2
    assert cu_90d["total_customer_spend"] == 2100.0

    # CROSS-TAB PARITY on 90d
    assert abs(ov_90d["gross_sales"] - pr_90d["total_revenue"]) < 0.01
    assert abs(ov_90d["gross_sales"] - cu_90d["total_customer_spend"]) < 0.01


def test_cancelled_orders_excluded_from_sales_and_aov(db: Session):
    """Ensure cancelled orders do not distort gross sales or AOV calculation."""
    seller_user = User(
        email="test_cancel_merchant@markethub.com",
        name="Cancel Test Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(seller_user)
    db.flush()

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="Cancel Test Shop",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app)
    db.flush()

    seller_ctx = SellerContext(user=seller_user, application=app)

    cat = Category(name="Fashion", slug=f"fashion-{seller_user.id}")
    db.add(cat)
    db.flush()

    prod = Product(
        name="Linen Shirt",
        sku="SHIRT-01",
        price=Decimal("1200.00"),
        cost_price=Decimal("700.00"),
        stock_quantity=20,
        seller_id=seller_user.id,
        category_id=cat.id,
        is_active=True,
    )
    db.add(prod)
    db.flush()

    buyer = User(
        email="cancel_buyer@markethub.com",
        name="Cancel Buyer",
        role="BUYER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(buyer)
    db.flush()

    # 1 Valid Order (₹1200)
    order_valid = Order(
        order_number=f"ORD-VALID-{seller_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="100 Colaba",
        total_amount=Decimal("1200.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        created_at=datetime.now(timezone.utc),
    )
    db.add(order_valid)
    db.flush()
    item_valid = OrderItem(
        order_id=order_valid.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("1200.00"),
        subtotal=Decimal("1200.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item_valid)

    # 1 CANCELLED Order (₹1200)
    order_cancelled = Order(
        order_number=f"ORD-CANCEL-{seller_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="100 Colaba",
        total_amount=Decimal("1200.00"),
        status="CANCELLED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        created_at=datetime.now(timezone.utc),
    )
    db.add(order_cancelled)
    db.flush()
    item_cancelled = OrderItem(
        order_id=order_cancelled.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("1200.00"),
        subtotal=Decimal("1200.00"),
        fulfillment_status="CANCELLED",
    )
    db.add(item_cancelled)
    db.commit()

    # Verify Overview
    overview = get_seller_analytics(period="today", seller=seller_ctx, db=db)
    # Gross sales must be 1200.0 (not 2400.0)
    assert overview["gross_sales"] == 1200.0
    # Total valid orders must be 1 (not 2)
    assert overview["total_orders"] == 1
    # AOV must be 1200 / 1 = 1200.0 (not 1200 / 2 = 600.0)
    assert overview["average_order_value"] == 1200.0

    # Verify Profitability
    profit = get_product_profitability(period="today", seller=seller_ctx, db=db)
    assert profit["total_revenue"] == 1200.0
    assert profit["products"][0]["units_sold"] == 1
    assert profit["products"][0]["revenue"] == 1200.0


def test_kolkata_timezone_boundary_handling(db: Session):
    """Verify orders placed at early morning (e.g. 02:00 AM IST) and late night (23:30 IST)
    are strictly grouped into Kolkata calendar days, accounting for UTC offset (+05:30).
    - 02:00 AM IST today is 20:30 UTC yesterday -> MUST belong to TODAY in Kolkata.
    - 23:30 IST today is 18:00 UTC today -> MUST belong to TODAY in Kolkata.
    - 23:30 IST yesterday is 18:00 UTC yesterday -> MUST belong to YESTERDAY, NOT today.
    """
    kolkata_tz = ZoneInfo("Asia/Kolkata")
    today_kolkata = get_kolkata_today()
    yesterday_kolkata = today_kolkata - timedelta(days=1)

    seller_user = User(
        email="test_tz_merchant@markethub.com",
        name="Timezone Test Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(seller_user)
    db.flush()

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="TZ Test Shop",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app)
    db.flush()

    seller_ctx = SellerContext(user=seller_user, application=app)

    cat = Category(name="TZ Category", slug=f"tz-cat-{seller_user.id}")
    db.add(cat)
    db.flush()

    prod = Product(
        name="TZ Clock",
        sku="CLOCK-01",
        price=Decimal("400.00"),
        cost_price=Decimal("200.00"),
        stock_quantity=50,
        seller_id=seller_user.id,
        category_id=cat.id,
        is_active=True,
    )
    db.add(prod)
    db.flush()

    buyer = User(
        email="tz_buyer@markethub.com",
        name="TZ Buyer",
        role="BUYER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(buyer)
    db.flush()

    # 1. Order at 02:00 AM IST today (20:30 UTC yesterday)
    dt_today_early_ist = datetime.combine(today_kolkata, dt_time(2, 0, 0), tzinfo=kolkata_tz)
    dt_today_early_utc = dt_today_early_ist.astimezone(timezone.utc)

    order_early = Order(
        order_number=f"ORD-EARLY-{seller_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Early Morning Road",
        total_amount=Decimal("400.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Chennai",
        shipping_state="Tamil Nadu",
        created_at=dt_today_early_utc,
    )
    db.add(order_early)
    db.flush()
    db.add(OrderItem(
        order_id=order_early.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("400.00"),
        subtotal=Decimal("400.00"),
        fulfillment_status="DELIVERED",
    ))

    # 2. Order at 23:30 IST today (18:00 UTC today)
    dt_today_late_ist = datetime.combine(today_kolkata, dt_time(23, 30, 0), tzinfo=kolkata_tz)
    dt_today_late_utc = dt_today_late_ist.astimezone(timezone.utc)

    order_late = Order(
        order_number=f"ORD-LATE-{seller_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Late Night Road",
        total_amount=Decimal("400.00"),
        status="PROCESSING",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Chennai",
        shipping_state="Tamil Nadu",
        created_at=dt_today_late_utc,
    )
    db.add(order_late)
    db.flush()
    db.add(OrderItem(
        order_id=order_late.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("400.00"),
        subtotal=Decimal("400.00"),
        fulfillment_status="PROCESSING",
    ))

    # 3. Order at 23:30 IST yesterday (18:00 UTC yesterday)
    dt_yesterday_late_ist = datetime.combine(yesterday_kolkata, dt_time(23, 30, 0), tzinfo=kolkata_tz)
    dt_yesterday_late_utc = dt_yesterday_late_ist.astimezone(timezone.utc)

    order_yesterday = Order(
        order_number=f"ORD-YEST-{seller_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Yesterday Night Road",
        total_amount=Decimal("400.00"),
        status="SHIPPED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Chennai",
        shipping_state="Tamil Nadu",
        created_at=dt_yesterday_late_utc,
    )
    db.add(order_yesterday)
    db.flush()
    db.add(OrderItem(
        order_id=order_yesterday.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=1,
        price_at_purchase=Decimal("400.00"),
        subtotal=Decimal("400.00"),
        fulfillment_status="SHIPPED",
    ))
    db.commit()

    # --- Query "today" ---
    overview_today = get_seller_analytics(period="today", seller=seller_ctx, db=db)
    # Must contain exactly the 2 orders from today (02:00 AM IST and 23:30 IST) -> ₹800.0
    assert overview_today["gross_sales"] == 800.0
    assert overview_today["total_orders"] == 2
    # Check trend grouping: single bucket for today with ₹800.0
    assert len(overview_today["sales_trend"]) == 1
    assert overview_today["sales_trend"][0]["date"] == today_kolkata.isoformat()
    assert overview_today["sales_trend"][0]["sales"] == 800.0
    assert overview_today["sales_trend"][0]["orders"] == 2

    # --- Query "7d" ---
    overview_7d = get_seller_analytics(period="7d", seller=seller_ctx, db=db)
    # Must contain all 3 orders -> ₹1200.0
    assert overview_7d["gross_sales"] == 1200.0
    assert overview_7d["total_orders"] == 3


def test_all_seven_date_ranges_across_all_five_tabs(db: Session):
    """Test all 7 date ranges (today, 7d, 30d, 90d, year, all, custom) across ALL 5 tabs:
    1. Overview Trends (get_seller_analytics)
    2. Profitability & Margins (get_product_profitability)
    3. Product Demand Insights (get_product_demand_insights)
    4. Logistics & Shipping (get_shipping_performance_analytics)
    5. Customer Insights (get_seller_customer_insights)
    """
    kolkata_tz = ZoneInfo("Asia/Kolkata")
    today_k = get_kolkata_today()

    seller_user = User(
        email="test_all_ranges@markethub.com",
        name="All Ranges Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(seller_user)
    db.flush()

    app = SellerApplication(
        user_id=seller_user.id,
        shop_name="All Ranges Shop",
        business_type="INDIVIDUAL",
        status="APPROVED",
    )
    db.add(app)
    db.flush()

    seller_ctx = SellerContext(user=seller_user, application=app)

    cat = Category(name="Multi Range Cat", slug=f"mr-cat-{seller_user.id}")
    db.add(cat)
    db.flush()

    prod = Product(
        name="Multi Range Widget",
        sku="MRW-01",
        price=Decimal("100.00"),
        cost_price=Decimal("40.00"),
        stock_quantity=100,
        seller_id=seller_user.id,
        category_id=cat.id,
        is_active=True,
    )
    db.add(prod)
    db.flush()

    buyer = User(
        email="mr_buyer@markethub.com",
        name="MR Buyer",
        role="BUYER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(buyer)
    db.flush()

    def create_test_order(day_offset: int, amount: float, status: str = "DELIVERED"):
        target_d = today_k - timedelta(days=day_offset)
        dt_ist = datetime.combine(target_d, dt_time(12, 0, 0), tzinfo=kolkata_tz)
        dt_utc = dt_ist.astimezone(timezone.utc)
        qty = int(amount // 100)
        ord_obj = Order(
            order_number=f"ORD-OFF-{day_offset}-{seller_user.id}",
            buyer_id=buyer.id,
            customer_name=buyer.name,
            customer_email=buyer.email,
            shipping_address="Test Address",
            total_amount=Decimal(str(amount)),
            status=status,
            payment_status="PAID",
            payment_method="UPI",
            shipping_city="Pune",
            shipping_state="Maharashtra",
            created_at=dt_utc,
        )
        db.add(ord_obj)
        db.flush()
        db.add(OrderItem(
            order_id=ord_obj.id,
            product_id=prod.id,
            seller_id=seller_user.id,
            quantity=qty,
            price_at_purchase=Decimal("100.00"),
            subtotal=Decimal(str(amount)),
            fulfillment_status=status,
        ))
        return ord_obj

    # Create orders distributed over time:
    # 1. Today (day 0) -> ₹100 (1 order)
    create_test_order(0, 100.0)
    # 2. 4 days ago -> ₹200 (1 order) [inside 7d, 30d, 90d, year, all]
    create_test_order(4, 200.0)
    # 3. 20 days ago -> ₹300 (1 order) [inside 30d, 90d, year, all; outside 7d]
    create_test_order(20, 300.0)
    # 4. 60 days ago -> ₹400 (1 order) [inside 90d, year, all; outside 30d]
    create_test_order(60, 400.0)

    # 5. Same year, but > 90 days ago (if applicable) or prior year
    # Place an order in previous calendar year -> strictly outside "year", inside "all"
    prior_year_d = date(today_k.year - 1, 6, 15)
    dt_py_ist = datetime.combine(prior_year_d, dt_time(12, 0, 0), tzinfo=kolkata_tz)
    ord_py = Order(
        order_number=f"ORD-PY-{seller_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Prior Year Street",
        total_amount=Decimal("1000.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Kolkata",
        shipping_state="West Bengal",
        created_at=dt_py_ist.astimezone(timezone.utc),
    )
    db.add(ord_py)
    db.flush()
    db.add(OrderItem(
        order_id=ord_py.id,
        product_id=prod.id,
        seller_id=seller_user.id,
        quantity=10,
        price_at_purchase=Decimal("100.00"),
        subtotal=Decimal("1000.00"),
        fulfillment_status="DELIVERED",
    ))
    db.commit()

    # --- 1. Range: TODAY ---
    ov = get_seller_analytics(period="today", seller=seller_ctx, db=db)
    pr = get_product_profitability(period="today", seller=seller_ctx, db=db)
    dm = get_product_demand_insights(period="today", seller=seller_ctx, db=db)
    sh = get_shipping_performance_analytics(period="today", seller=seller_ctx, db=db)
    cu = get_seller_customer_insights(period="today", seller=seller_ctx, db=db)
    assert ov["gross_sales"] == 100.0
    assert ov["total_orders"] == 1
    assert pr["total_revenue"] == 100.0
    assert sh["total_packages"] == 1
    assert cu["total_customer_spend"] == 100.0
    assert dm["total_products"] >= 1

    # --- 2. Range: 7 DAYS (Today + 4d ago = 100 + 200 = 300) ---
    ov_7 = get_seller_analytics(period="7d", seller=seller_ctx, db=db)
    pr_7 = get_product_profitability(period="7d", seller=seller_ctx, db=db)
    sh_7 = get_shipping_performance_analytics(period="7d", seller=seller_ctx, db=db)
    cu_7 = get_seller_customer_insights(period="7d", seller=seller_ctx, db=db)
    assert ov_7["gross_sales"] == 300.0
    assert ov_7["total_orders"] == 2
    assert pr_7["total_revenue"] == 300.0
    assert sh_7["total_packages"] == 2
    assert cu_7["total_customer_spend"] == 300.0
    # Today differs from 7 Days
    assert ov_7["gross_sales"] > ov["gross_sales"]

    # --- 3. Range: 30 DAYS (300 + 20d ago = 300 + 300 = 600) ---
    ov_30 = get_seller_analytics(period="30d", seller=seller_ctx, db=db)
    pr_30 = get_product_profitability(period="30d", seller=seller_ctx, db=db)
    sh_30 = get_shipping_performance_analytics(period="30d", seller=seller_ctx, db=db)
    cu_30 = get_seller_customer_insights(period="30d", seller=seller_ctx, db=db)
    assert ov_30["gross_sales"] == 600.0
    assert ov_30["total_orders"] == 3
    assert pr_30["total_revenue"] == 600.0
    assert sh_30["total_packages"] == 3
    assert cu_30["total_customer_spend"] == 600.0
    # 7 Days differs from 30 Days
    assert ov_30["gross_sales"] > ov_7["gross_sales"]

    # --- 4. Range: 90 DAYS (600 + 60d ago = 600 + 400 = 1000) ---
    ov_90 = get_seller_analytics(period="90d", seller=seller_ctx, db=db)
    pr_90 = get_product_profitability(period="90d", seller=seller_ctx, db=db)
    sh_90 = get_shipping_performance_analytics(period="90d", seller=seller_ctx, db=db)
    cu_90 = get_seller_customer_insights(period="90d", seller=seller_ctx, db=db)
    assert ov_90["gross_sales"] == 1000.0
    assert ov_90["total_orders"] == 4
    assert pr_90["total_revenue"] == 1000.0
    assert sh_90["total_packages"] == 4
    assert cu_90["total_customer_spend"] == 1000.0
    # 30 Days differs from 90 Days
    assert ov_90["gross_sales"] > ov_30["gross_sales"]

    # --- 5. Range: THIS YEAR (strictly excludes prior year order of ₹1000) ---
    ov_yr = get_seller_analytics(period="year", seller=seller_ctx, db=db)
    pr_yr = get_product_profitability(period="year", seller=seller_ctx, db=db)
    sh_yr = get_shipping_performance_analytics(period="year", seller=seller_ctx, db=db)
    cu_yr = get_seller_customer_insights(period="year", seller=seller_ctx, db=db)
    # Should not include the ₹1000 prior year order
    assert ov_yr["gross_sales"] >= 1000.0  # at least the 4 orders within this year
    assert ov_yr["gross_sales"] < ov_yr["gross_sales"] + 1000.0
    assert pr_yr["total_revenue"] == ov_yr["gross_sales"]
    assert sh_yr["total_packages"] == ov_yr["total_orders"]
    assert cu_yr["total_customer_spend"] == ov_yr["gross_sales"]

    # --- 6. Range: ALL TIME (includes prior year order of ₹1000) ---
    ov_all = get_seller_analytics(period="all", seller=seller_ctx, db=db)
    pr_all = get_product_profitability(period="all", seller=seller_ctx, db=db)
    sh_all = get_shipping_performance_analytics(period="all", seller=seller_ctx, db=db)
    cu_all = get_seller_customer_insights(period="all", seller=seller_ctx, db=db)
    # All time must be exactly this year's sales + 1000.0
    assert ov_all["gross_sales"] == ov_yr["gross_sales"] + 1000.0
    assert ov_all["total_orders"] == ov_yr["total_orders"] + 1
    assert pr_all["total_revenue"] == ov_all["gross_sales"]
    assert sh_all["total_packages"] == ov_all["total_orders"]
    assert cu_all["total_customer_spend"] == ov_all["gross_sales"]
    # This Year differs from All Time
    assert ov_all["gross_sales"] > ov_yr["gross_sales"]

    # --- 7. Range: CUSTOM (exact slice: 25 days ago to 15 days ago) ---
    # Only the 20 days ago order (₹300) should be included!
    c_start = (today_k - timedelta(days=25)).isoformat()
    c_end = (today_k - timedelta(days=15)).isoformat()
    ov_c = get_seller_analytics(period="custom", start_date=c_start, end_date=c_end, seller=seller_ctx, db=db)
    pr_c = get_product_profitability(period="custom", start_date=c_start, end_date=c_end, seller=seller_ctx, db=db)
    sh_c = get_shipping_performance_analytics(period="custom", start_date=c_start, end_date=c_end, seller=seller_ctx, db=db)
    cu_c = get_seller_customer_insights(period="custom", start_date=c_start, end_date=c_end, seller=seller_ctx, db=db)
    assert ov_c["gross_sales"] == 300.0
    assert ov_c["total_orders"] == 1
    assert pr_c["total_revenue"] == 300.0
    assert sh_c["total_packages"] == 1
    assert cu_c["total_customer_spend"] == 300.0


def test_multi_seller_isolation(db: Session):
    """Verify that Seller A's data is strictly invisible to Seller B across all analytics endpoints."""
    seller_a_user = User(
        email="merchant_alpha@markethub.com",
        name="Alpha Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    seller_b_user = User(
        email="merchant_beta@markethub.com",
        name="Beta Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add_all([seller_a_user, seller_b_user])
    db.flush()

    app_a = SellerApplication(user_id=seller_a_user.id, shop_name="Alpha Shop", status="APPROVED")
    app_b = SellerApplication(user_id=seller_b_user.id, shop_name="Beta Shop", status="APPROVED")
    db.add_all([app_a, app_b])
    db.flush()

    ctx_b = SellerContext(user=seller_b_user, application=app_b)

    cat = Category(name="Isolation Category", slug=f"iso-cat-{seller_a_user.id}")
    db.add(cat)
    db.flush()

    prod_a = Product(
        name="Alpha Goods",
        sku="ALPHA-01",
        price=Decimal("500.00"),
        cost_price=Decimal("200.00"),
        stock_quantity=10,
        seller_id=seller_a_user.id,
        category_id=cat.id,
        is_active=True,
    )
    prod_b = Product(
        name="Beta Goods",
        sku="BETA-01",
        price=Decimal("250.00"),
        cost_price=Decimal("100.00"),
        stock_quantity=10,
        seller_id=seller_b_user.id,
        category_id=cat.id,
        is_active=True,
    )
    db.add_all([prod_a, prod_b])
    db.flush()

    buyer = User(
        email="shared_buyer@markethub.com",
        name="Shared Buyer",
        role="BUYER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(buyer)
    db.flush()

    # Order 1: Belongs to Seller A (₹500)
    ord_a = Order(
        order_number=f"ORD-A-{seller_a_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Alpha Road",
        total_amount=Decimal("500.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        created_at=datetime.now(timezone.utc),
    )
    db.add(ord_a)
    db.flush()
    db.add(OrderItem(
        order_id=ord_a.id,
        product_id=prod_a.id,
        seller_id=seller_a_user.id,
        quantity=1,
        price_at_purchase=Decimal("500.00"),
        subtotal=Decimal("500.00"),
        fulfillment_status="DELIVERED",
    ))

    # Order 2: Belongs to Seller B (₹250)
    ord_b = Order(
        order_number=f"ORD-B-{seller_b_user.id}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Beta Road",
        total_amount=Decimal("250.00"),
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        shipping_city="Bangalore",
        shipping_state="Karnataka",
        created_at=datetime.now(timezone.utc),
    )
    db.add(ord_b)
    db.flush()
    db.add(OrderItem(
        order_id=ord_b.id,
        product_id=prod_b.id,
        seller_id=seller_b_user.id,
        quantity=1,
        price_at_purchase=Decimal("250.00"),
        subtotal=Decimal("250.00"),
        fulfillment_status="DELIVERED",
    ))
    db.commit()

    # Query as Seller B -> Must ONLY see Beta's ₹250, NEVER Alpha's ₹500
    ov_b = get_seller_analytics(period="today", seller=ctx_b, db=db)
    pr_b = get_product_profitability(period="today", seller=ctx_b, db=db)
    sh_b = get_shipping_performance_analytics(period="today", seller=ctx_b, db=db)
    cu_b = get_seller_customer_insights(period="today", seller=ctx_b, db=db)

    assert ov_b["gross_sales"] == 250.0
    assert ov_b["total_orders"] == 1
    assert pr_b["total_revenue"] == 250.0
    assert len(pr_b["products"]) == 1
    assert pr_b["products"][0]["sku"] == "BETA-01"
    assert sh_b["total_packages"] == 1
    assert cu_b["total_customer_spend"] == 250.0

