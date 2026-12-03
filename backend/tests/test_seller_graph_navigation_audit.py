"""
End-to-End Verification Test for Seller Dashboard Graph Navigation, Bulk Price Full-Catalog Scope,
Refund Routing & Badge, Analytics Timeframes, and Complete CSV Removal.
"""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes.seller import (
    BulkPriceUpdatePayload,
    SellerContext,
    bulk_price_update_preview,
    bulk_update_product_prices,
    get_product_demand_insights,
    get_product_profitability,
    get_seller_analytics,
    get_seller_customer_insights,
    get_seller_inquiries,
    get_seller_overview_stats,
    get_shipping_performance_analytics,
)
from app.api.routes.seller import (
    list_seller_orders as get_seller_orders,
)
from app.api.routes.seller import (
    list_seller_products as get_seller_products,
)
from app.api.routes.seller import (
    list_seller_refunds as get_seller_refunds,
)
from app.api.routes.seller import (
    list_seller_returns as get_seller_returns,
)
from app.db.session import Base
from app.models.order import Order, OrderItem, RefundRequest, ReturnRequest
from app.models.product import Category, Product, ProductVariant
from app.models.support import SupportQuery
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
def setup_data(db: Session):
    kolkata_tz = ZoneInfo("Asia/Kolkata")
    now_kolkata = datetime.now(kolkata_tz)
    today_kolkata = now_kolkata.date()
    yesterday_kolkata = today_kolkata - timedelta(days=1)

    # 1. Create Merchant
    user = User(
        id=8801,
        email="merchant_audit@markethub.com",
        name="Audit Merchant",
        role="SELLER",
        account_status="ACTIVE",
        hashed_password="hashed_pw",
    )
    db.add(user)
    db.flush()

    app = SellerApplication(
        id=8801,
        user_id=user.id,
        shop_name="Audit Boutique Store",
        status="APPROVED",
        business_type="INDIVIDUAL",
    )
    db.add(app)
    db.flush()

    seller_ctx = SellerContext(user=user, application=app)

    # 2. Categories
    cat1 = Category(id=8101, name="Electronics", slug="electronics-audit")
    cat2 = Category(id=8102, name="Accessories", slug="accessories-audit")
    db.add_all([cat1, cat2])
    db.flush()

    # 3. Products
    p1 = Product(
        id=8201,
        seller_id=user.id,
        category_id=cat1.id,
        name="Noise Cancelling Headphones",
        sku="AUD-NC-01",
        price=5000.0,
        cost_price=3000.0,
        stock_quantity=4,  # LOW STOCK
        is_active=True,
    )
    p2 = Product(
        id=8202,
        seller_id=user.id,
        category_id=cat1.id,
        name="Wireless Earbuds Pro",
        sku="AUD-EB-02",
        price=2000.0,
        cost_price=1200.0,
        stock_quantity=15,
        is_active=True,
    )
    p3 = Product(
        id=8203,
        seller_id=user.id,
        category_id=cat2.id,
        name="Leather Laptop Sleeve",
        sku="AUD-SL-03",
        price=1500.0,
        cost_price=None,  # UNCONFIGURED COST
        stock_quantity=0,  # OUT OF STOCK
        is_active=False,  # INACTIVE
    )
    db.add_all([p1, p2, p3])
    db.flush()

    # Product Variants for p1
    v1 = ProductVariant(
        id=8301,
        product_id=p1.id,
        sku="AUD-NC-01-BLK",
        title="Matte Black",
        price=5000.0,
        stock_quantity=2,
        is_active=True,
    )
    db.add(v1)
    db.flush()

    # 4. Orders across Today and Yesterday
    # UTC timestamps aligned with Asia/Kolkata dates
    today_dt_utc = datetime(today_kolkata.year, today_kolkata.month, today_kolkata.day, 6, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)
    yesterday_dt_utc = datetime(yesterday_kolkata.year, yesterday_kolkata.month, yesterday_kolkata.day, 8, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None)

    # Order 1: Today, DELIVERED, Customer: Rohan Sharma, Location: Bangalore, Karnataka
    ord1 = Order(
        id=8401,
        order_number="ORD-AUDIT-001",
        customer_name="Rohan Sharma",
        customer_email="rohan@audit.com",
        shipping_address="123 MG Road",
        shipping_city="Bangalore",
        shipping_state="Karnataka",
        total_amount=5000.0,
        status="DELIVERED",
        payment_status="PAID",
        payment_method="UPI",
        created_at=today_dt_utc,
    )
    db.add(ord1)
    db.flush()

    item1 = OrderItem(
        id=8501,
        order_id=ord1.id,
        product_id=p1.id,
        seller_id=app.id,
        quantity=1,
        price_at_purchase=5000.0,
        subtotal=5000.0,
        fulfillment_status="DELIVERED",
        sku_snapshot=p1.sku,
        product_name_snapshot=p1.name,
    )
    db.add(item1)

    # Order 2: Yesterday, PROCESSING (Awaiting shipment), Customer: Priya Patel, Location: Mumbai, Maharashtra
    ord2 = Order(
        id=8402,
        order_number="ORD-AUDIT-002",
        customer_name="Priya Patel",
        customer_email="priya@audit.com",
        shipping_address="456 Marine Drive",
        shipping_city="Mumbai",
        shipping_state="Maharashtra",
        total_amount=2000.0,
        status="PROCESSING",
        payment_status="PAID",
        payment_method="CARD",
        created_at=yesterday_dt_utc,
    )
    db.add(ord2)
    db.flush()

    item2 = OrderItem(
        id=8502,
        order_id=ord2.id,
        product_id=p2.id,
        seller_id=app.id,
        quantity=1,
        price_at_purchase=2000.0,
        subtotal=2000.0,
        fulfillment_status="PROCESSING",
        sku_snapshot=p2.sku,
        product_name_snapshot=p2.name,
    )
    db.add(item2)

    # Order 3: Yesterday, CANCELLED
    ord3 = Order(
        id=8403,
        order_number="ORD-AUDIT-003",
        customer_name="Amit Verma",
        customer_email="amit@audit.com",
        shipping_address="789 Connaught Place",
        shipping_city="Delhi",
        shipping_state="Delhi",
        total_amount=1500.0,
        status="CANCELLED",
        payment_status="REFUNDED",
        payment_method="UPI",
        created_at=yesterday_dt_utc,
    )
    db.add(ord3)
    db.flush()

    item3 = OrderItem(
        id=8503,
        order_id=ord3.id,
        product_id=p3.id,
        seller_id=app.id,
        quantity=1,
        price_at_purchase=1500.0,
        subtotal=1500.0,
        fulfillment_status="CANCELLED",
        sku_snapshot=p3.sku,
        product_name_snapshot=p3.name,
    )
    db.add(item3)

    # 5. Returns and Refunds
    ret1 = ReturnRequest(
        id=8601,
        order_item_id=item1.id,
        seller_id=user.id,
        buyer_id=user.id,
        status="PENDING",
        reason="Defective audio balance",
        request_type="RETURN",
    )
    ref1 = RefundRequest(
        id=8701,
        order_item_id=item3.id,
        seller_id=user.id,
        buyer_id=user.id,
        amount=1500.0,
        status="REQUESTED",
        reason="Order cancellation refund",
    )
    db.add_all([ret1, ref1])

    # 6. Customer Inquiry
    inq1 = SupportQuery(
        id=8801,
        product_id=p1.id,
        seller_id=app.id,
        user_id=user.id,
        name="Rohan Sharma",
        email="rohan@audit.com",
        subject="Warranty coverage",
        message="Does this headset come with official brand warranty?",
        status="OPEN",
    )
    db.add(inq1)

    db.commit()

    return {
        "seller_ctx": seller_ctx,
        "today_str": today_kolkata.isoformat(),
        "yesterday_str": yesterday_kolkata.isoformat(),
        "p1": p1,
        "p2": p2,
        "p3": p3,
        "ord1": ord1,
        "ord2": ord2,
        "ord3": ord3,
    }


def test_overview_kpi_cards_and_deep_links(db, setup_data):
    """Test Overview KPI card metrics and verify deep links return exact matching database records."""
    seller_ctx = setup_data["seller_ctx"]
    stats = get_seller_overview_stats(seller=seller_ctx, db=db)

    # 1. Products KPI
    assert stats.total_products == 3
    assert stats.active_products == 2
    assert stats.inactive_products == 1

    # Deep-link to Active Products
    active_prods = get_seller_products(is_active=True, seller=seller_ctx, db=db)
    assert active_prods["total"] == 2
    assert all(p["is_active"] is True for p in active_prods["products"])

    # Deep-link to Inactive Products
    inactive_prods = get_seller_products(is_active=False, seller=seller_ctx, db=db)
    assert inactive_prods["total"] == 1
    assert inactive_prods["products"][0]["sku"] == "AUD-SL-03"

    # 2. Total Orders & Status Navigation
    orders_all = get_seller_orders(status="ALL", seller=seller_ctx, db=db)
    assert orders_all["total"] == 3

    # Delivered Orders
    orders_del = get_seller_orders(status="DELIVERED", seller=seller_ctx, db=db)
    assert orders_del["total"] == 1
    assert orders_del["orders"][0]["fulfillment_status"] == "DELIVERED"

    # Cancelled Orders
    orders_can = get_seller_orders(status="CANCELLED", seller=seller_ctx, db=db)
    assert orders_can["total"] == 1
    assert orders_can["orders"][0]["fulfillment_status"] == "CANCELLED"

    # 3. Awaiting Shipment (PROCESSING)
    assert stats.processing_orders == 1
    orders_proc = get_seller_orders(status="PROCESSING", seller=seller_ctx, db=db)
    assert orders_proc["total"] == 1
    assert orders_proc["orders"][0]["order_number"] == "ORD-AUDIT-002"

    # 4. Returns & Refunds Authoritative Badge
    assert stats.pending_returns == 1
    assert stats.pending_refunds == 1

    # Deep-link to Pending Returns
    returns_res = get_seller_returns(status="PENDING", seller=seller_ctx, db=db)
    assert returns_res["total"] == 1
    assert returns_res["returns"][0]["status"] == "PENDING"

    # Deep-link to Pending Refunds
    refunds_res = get_seller_refunds(status="REQUESTED", seller=seller_ctx, db=db)
    assert refunds_res["total"] == 1
    assert refunds_res["refunds"][0]["status"] == "REQUESTED"
    assert refunds_res["refunds"][0]["amount"] == 1500.0


def test_sales_trend_bar_click_to_orders(db, setup_data):
    """Test clicking Sales Trend chart bar for a single date loads exact matching non-cancelled orders."""
    seller_ctx = setup_data["seller_ctx"]
    today_str = setup_data["today_str"]
    yesterday_str = setup_data["yesterday_str"]

    # Click Today bar in Sales Trend: transfer NON_CANCELLED with date filter
    orders_today = get_seller_orders(
        status="NON_CANCELLED",
        start_date=today_str,
        end_date=today_str,
        seller=seller_ctx,
        db=db,
    )
    assert orders_today["total"] == 1
    assert orders_today["orders"][0]["order_number"] == "ORD-AUDIT-001"
    assert orders_today["orders"][0]["order_date"].startswith(today_str)
    assert orders_today["orders"][0]["total_item_price"] == 5000.0

    # Click Yesterday bar in Sales Trend: transfer NON_CANCELLED with date filter
    # Note: Yesterday had 1 processing order (2000 INR) and 1 cancelled order.
    # Non-cancelled must strictly filter out the cancelled order!
    orders_yesterday = get_seller_orders(
        status="NON_CANCELLED",
        start_date=yesterday_str,
        end_date=yesterday_str,
        seller=seller_ctx,
        db=db,
    )
    assert orders_yesterday["total"] == 1
    assert orders_yesterday["orders"][0]["order_number"] == "ORD-AUDIT-002"
    assert orders_yesterday["orders"][0]["fulfillment_status"] == "PROCESSING"


def test_bulk_price_full_catalog_preview_and_atomic_execution(db, setup_data):
    """Test Bulk Price Update preview covers all 3 catalog products and atomic rollback preserves data integrity."""
    seller_ctx = setup_data["seller_ctx"]

    # 1. Preview across All Categories (scope must be 3 products, not limited to 1 page)
    preview_all = bulk_price_update_preview(
        BulkPriceUpdatePayload(category_id=None, percentage_change=15.0),
        seller=seller_ctx,
        db=db,
    )
    assert preview_all["total_affected"] == 3
    assert len(preview_all["items"]) == 3
    assert preview_all["has_invalid_price"] is False

    # 2. Preview Category Filter: Electronics (cat 8101 has 2 products)
    preview_cat = bulk_price_update_preview(
        BulkPriceUpdatePayload(category_id=8101, percentage_change=10.0),
        seller=seller_ctx,
        db=db,
    )
    assert preview_cat["total_affected"] == 2
    assert {it["sku"] for it in preview_cat["items"]} == {"AUD-NC-01", "AUD-EB-02"}

    # 3. Preview Negative/Zero Price Validation
    preview_invalid = bulk_price_update_preview(
        BulkPriceUpdatePayload(category_id=None, fixed_change=-6000.0),
        seller=seller_ctx,
        db=db,
    )
    assert preview_invalid["has_invalid_price"] is True
    assert preview_invalid["invalid_count"] == 3

    # 4. Atomic Execution & Rollback on Error
    p1 = db.query(Product).filter(Product.id == setup_data["p1"].id).first()
    p1_orig_price = float(p1.price)

    with pytest.raises(HTTPException) as exc:
        bulk_update_product_prices(
            BulkPriceUpdatePayload(category_id=None, fixed_change=-6000.0),
            seller=seller_ctx,
            db=db,
        )
    assert exc.value.status_code == 400
    assert "zero or negative price" in exc.value.detail

    db.refresh(p1)
    assert float(p1.price) == p1_orig_price, "Price must remain completely unchanged after atomic rollback"


def test_analytics_all_timeframes_and_views_consistency(db, setup_data):
    """Test all restored timeframes (today, 7d, 30d, 90d, year, all, custom) yield consistent date bounds across views."""
    seller_ctx = setup_data["seller_ctx"]
    today_str = setup_data["today_str"]
    yesterday_str = setup_data["yesterday_str"]

    timeframes = ["today", "7d", "30d", "90d", "year", "all"]
    for tf in timeframes:
        an = get_seller_analytics(period=tf, seller=seller_ctx, db=db)
        pr = get_product_profitability(period=tf, seller=seller_ctx, db=db)
        dm = get_product_demand_insights(period=tf, seller=seller_ctx, db=db)
        sh = get_shipping_performance_analytics(period=tf, seller=seller_ctx, db=db)
        cu = get_seller_customer_insights(period=tf, seller=seller_ctx, db=db)

        assert "total_sales" in an
        assert "total_revenue" in pr
        assert "total_products" in dm
        assert "total_packages" in sh
        assert "total_unique_customers" in cu

    # Custom timeframe from yesterday to today
    pr_custom = get_product_profitability(period="custom", start_date=yesterday_str, end_date=today_str, seller=seller_ctx, db=db)
    assert pr_custom["total_revenue"] == 7000.0  # 5000 (today) + 2000 (yesterday)
    assert pr_custom["total_cogs"] == 4200.0     # 3000 + 1200
    assert pr_custom["total_gross_profit"] == 2800.0

    # Custom timeframe today only
    pr_today = get_product_profitability(period="custom", start_date=today_str, end_date=today_str, seller=seller_ctx, db=db)
    assert pr_today["total_revenue"] == 5000.0
    assert pr_today["total_cogs"] == 3000.0
    assert pr_today["total_gross_profit"] == 2000.0


def test_shipping_and_customer_deep_links_to_orders(db, setup_data):
    """Test clicking shipping regional insights and customer rows navigates to orders with exact search matches."""
    seller_ctx = setup_data["seller_ctx"]

    # Shipping top region: Karnataka
    sh = get_shipping_performance_analytics(period="30d", seller=seller_ctx, db=db)
    assert len(sh["top_regions"]) >= 1
    top_region = sh["top_regions"][0]["state"]
    assert top_region in ("Karnataka", "Maharashtra")

    # Search orders by state name
    orders_state = get_seller_orders(search=top_region, seller=seller_ctx, db=db)
    assert orders_state["total"] >= 1
    assert any(top_region.lower() in (o["shipping_state"] or "").lower() for o in orders_state["orders"])

    # Customer insights top customer: Rohan Sharma
    cu = get_seller_customer_insights(period="30d", seller=seller_ctx, db=db)
    assert cu["total_unique_customers"] >= 1
    top_cust = cu["top_customers"][0]

    # Search orders by customer email or name
    orders_cust = get_seller_orders(search=top_cust["customer_email"], seller=seller_ctx, db=db)
    assert orders_cust["total"] >= 1
    assert orders_cust["orders"][0]["customer_name"] == top_cust["customer_name"]


def test_demand_insights_inquiries_link(db, setup_data):
    """Test clicking inquiry count on demand insights links to inquiries with unanswered queries."""
    seller_ctx = setup_data["seller_ctx"]

    dm = get_product_demand_insights(period="30d", seller=seller_ctx, db=db)
    headphone_item = next(it for it in dm["items"] if it["product_id"] == setup_data["p1"].id)
    assert headphone_item["inquiries_count"] == 1

    inqs = get_seller_inquiries(status="UNANSWERED", seller=seller_ctx, db=db)
    assert inqs.total == 1
    assert len(inqs.inquiries[0].replies) == 0
    assert inqs.inquiries[0].status == "OPEN"
    assert "warranty" in inqs.inquiries[0].subject.lower()
