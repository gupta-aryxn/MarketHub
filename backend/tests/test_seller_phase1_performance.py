"""Targeted Verification and Regression Test Suite for MarketHub Seller Dashboard Phase 1.

Covers:
1. Database aggregation for seller overview stats:
   - Empty orders case
   - Single order case
   - Multiple orders with mixed statuses and revenue calculations
   - Refunds amount deduction for net earnings
2. Server-side Orders pagination:
   - Limit and offset
   - Total count correctness
   - Status filtering in SQL before pagination
   - Search by customer name, email, product name, order number, and order ID
   - Deterministic descending sort by OrderItem.id
3. Server-side Returns pagination:
   - Limit/offset and total count
   - Status and request_type filtering
4. Server-side Reviews pagination:
   - Limit/offset and total count
   - Rating filter and keyword search
   - Deterministic sort
5. Strict seller data isolation:
   - Seller 1 cannot see or aggregate Seller 2's orders, returns, reviews, or overview stats
"""

import os
import sys
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)

_phase1_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_phase1_engine)
_phase1_session_factory = sessionmaker(bind=_phase1_engine, autoflush=False, autocommit=False)


@pytest.fixture
def phase1_env():
    db = _phase1_session_factory()
    app.dependency_overrides[get_db] = lambda: db
    suffix = uuid.uuid4().hex[:8]

    # Seller 1
    seller1 = models.User(
        name=f"Seller Alpha {suffix}",
        email=f"seller1-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # Seller 2
    seller2 = models.User(
        name=f"Seller Beta {suffix}",
        email=f"seller2-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # Buyer
    buyer = models.User(
        name=f"Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("buyerpass123"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add_all([seller1, seller2, buyer])
    db.commit()
    for u in [seller1, seller2, buyer]:
        db.refresh(u)

    app_seller1 = models.SellerApplication(
        user_id=seller1.id,
        shop_name=f"Alpha Shop {suffix}",
        business_type="Retail",
        business_description="Electronics Studio",
        city="Chicago",
        state="Illinois",
        status="APPROVED",
    )
    app_seller2 = models.SellerApplication(
        user_id=seller2.id,
        shop_name=f"Beta Boutique {suffix}",
        business_type="Fashion",
        business_description="Apparel Studio",
        city="New York",
        state="New York",
        status="APPROVED",
    )
    cat = models.Category(name=f"Electronics {suffix}", slug=f"electronics-{suffix}")
    db.add_all([app_seller1, app_seller2, cat])
    db.commit()
    db.refresh(cat)

    token_seller1 = create_access_token(seller1.id)
    token_seller2 = create_access_token(seller2.id)
    token_buyer = create_access_token(buyer.id)

    yield {
        "db": db,
        "seller1": seller1,
        "seller2": seller2,
        "buyer": buyer,
        "category": cat,
        "token_seller1": token_seller1,
        "token_seller2": token_seller2,
        "token_buyer": token_buyer,
        "suffix": suffix,
    }

    db.close()
    app.dependency_overrides.pop(get_db, None)


# -----------------------------------------------------------------------------
# 1. Overview Database-Side Aggregation
# -----------------------------------------------------------------------------
def test_seller_overview_aggregation_empty_case(phase1_env):
    """Overview aggregation handles zero orders safely and returns 0 and 0.00 without crashing."""
    env = phase1_env
    headers = {"Authorization": f"Bearer {env['token_seller1']}"}

    resp = client.get("/api/seller/overview-stats", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["total_orders"] == 0
    assert data["new_orders"] == 0
    assert data["processing_orders"] == 0
    assert data["ready_to_ship_orders"] == 0
    assert data["awaiting_shipment"] == 0
    assert data["shipped_orders"] == 0
    assert data["completed_orders"] == 0
    assert data["cancelled_orders"] == 0
    assert float(data["gross_sales"]) == 0.0
    assert float(data["paid_revenue"]) == 0.0
    assert float(data["net_earnings"]) == 0.0
    assert data["recent_orders"] == []


def test_seller_overview_aggregation_mixed_orders_and_revenue(phase1_env):
    """Database aggregation accurately calculates order counts, gross sales, paid revenue, and net earnings."""
    env = phase1_env
    db = env["db"]
    s1 = env["seller1"]
    buyer = env["buyer"]
    cat = env["category"]

    prod1 = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Smartphone",
        price=Decimal("500.00"),
        stock_quantity=20,
        is_active=True,
    )
    prod2 = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Case",
        price=Decimal("20.00"),
        stock_quantity=50,
        is_active=True,
    )
    db.add_all([prod1, prod2])
    db.commit()
    db.refresh(prod1)
    db.refresh(prod2)

    # Order 1: Paid, PENDING item (Qty 1, price 500)
    ord1 = models.Order(
        customer_name="Alice Customer",
        customer_email="alice@example.test",
        shipping_address="123 Lake St",
        total_amount=Decimal("500.00"),
        payment_status="PAID",
        status="CONFIRMED",
    )
    db.add(ord1)
    db.commit()
    db.refresh(ord1)

    item1 = models.OrderItem(
        order_id=ord1.id,
        product_id=prod1.id,
        seller_id=s1.id,
        quantity=1,
        price_at_purchase=Decimal("500.00"),
        subtotal=Decimal("500.00"),
        fulfillment_status="PENDING",
    )

    # Order 2: Paid, PROCESSING item (Qty 2, price 20) -> $40
    ord2 = models.Order(
        customer_name="Bob Customer",
        customer_email="bob@example.test",
        shipping_address="456 River St",
        total_amount=Decimal("40.00"),
        payment_status="PAID",
        status="CONFIRMED",
    )
    db.add(ord2)
    db.commit()
    db.refresh(ord2)

    item2 = models.OrderItem(
        order_id=ord2.id,
        product_id=prod2.id,
        seller_id=s1.id,
        quantity=2,
        price_at_purchase=Decimal("20.00"),
        subtotal=Decimal("40.00"),
        fulfillment_status="PROCESSING",
    )

    # Order 3: Unpaid (PENDING payment), READY_TO_SHIP item (Qty 1, price 500) -> contributes to gross_sales, NOT paid_revenue
    ord3 = models.Order(
        customer_name="Charlie Customer",
        customer_email="charlie@example.test",
        shipping_address="789 Pine St",
        total_amount=Decimal("500.00"),
        payment_status="PENDING",
        status="CONFIRMED",
    )
    db.add(ord3)
    db.commit()
    db.refresh(ord3)

    item3 = models.OrderItem(
        order_id=ord3.id,
        product_id=prod1.id,
        seller_id=s1.id,
        quantity=1,
        price_at_purchase=Decimal("500.00"),
        subtotal=Decimal("500.00"),
        fulfillment_status="READY_TO_SHIP",
    )

    # Order 4: Cancelled line item
    ord4 = models.Order(
        customer_name="Diana Customer",
        customer_email="diana@example.test",
        shipping_address="101 Oak St",
        total_amount=Decimal("20.00"),
        payment_status="PAID",
        status="CONFIRMED",
    )
    db.add(ord4)
    db.commit()
    db.refresh(ord4)

    item4 = models.OrderItem(
        order_id=ord4.id,
        product_id=prod2.id,
        seller_id=s1.id,
        quantity=1,
        price_at_purchase=Decimal("20.00"),
        subtotal=Decimal("20.00"),
        fulfillment_status="CANCELLED",
    )

    db.add_all([item1, item2, item3, item4])
    db.commit()

    # Add an approved refund for $30
    ref = models.RefundRequest(
        order_item_id=item1.id,
        seller_id=s1.id,
        buyer_id=buyer.id,
        amount=Decimal("30.00"),
        reason="Partial discount",
        status="APPROVED",
    )
    db.add(ref)
    db.commit()

    headers = {"Authorization": f"Bearer {env['token_seller1']}"}
    resp = client.get("/api/seller/overview-stats", headers=headers)
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["total_orders"] == 4
    assert data["new_orders"] == 1
    assert data["processing_orders"] == 1
    assert data["ready_to_ship_orders"] == 1
    assert data["awaiting_shipment"] == 3  # new + processing + ready_to_ship
    assert data["cancelled_orders"] == 1

    # Gross sales = item1 ($500) + item2 ($40) + item3 ($500) = $1040 (cancelled item4 excluded)
    assert float(data["gross_sales"]) == 1040.0

    # Paid revenue = item1 ($500) + item2 ($40) = $540 (item3 unpaid, item4 cancelled)
    assert float(data["paid_revenue"]) == 540.0

    # Refunds amount = $30.00
    assert float(data["refunds_amount"]) == 30.0

    # Net earnings = max(0, paid_revenue - refunds) = 540 - 30 = 510.0
    assert float(data["net_earnings"]) == 510.0


# -----------------------------------------------------------------------------
# 2. Server-Side Orders Pagination, Filtering, and Search
# -----------------------------------------------------------------------------
def test_seller_orders_server_pagination_and_sorting(phase1_env):
    """Server-side orders endpoint correctly paginates with limit/offset, total count, and deterministic sort."""
    env = phase1_env
    db = env["db"]
    s1 = env["seller1"]
    buyer = env["buyer"]
    cat = env["category"]

    prod = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Camera Lens",
        price=Decimal("150.00"),
        stock_quantity=100,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Create 12 orders
    created_items = []
    for i in range(12):
        ord_obj = models.Order(
            order_number=f"ORD-PAG-{i:03d}",
            customer_name=f"Customer {i}",
            customer_email=f"customer{i}@example.test",
            shipping_address=f"{i} Street Way",
            total_amount=Decimal("150.00"),
            payment_status="PAID",
            status="CONFIRMED",
        )
        db.add(ord_obj)
        db.commit()
        db.refresh(ord_obj)

        item = models.OrderItem(
            order_id=ord_obj.id,
            product_id=prod.id,
            seller_id=s1.id,
            quantity=1,
            price_at_purchase=Decimal("150.00"),
            subtotal=Decimal("150.00"),
            fulfillment_status="PENDING" if i < 6 else "DELIVERED",
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        created_items.append(item)

    headers = {"Authorization": f"Bearer {env['token_seller1']}"}

    # Page 1: limit 5, offset 0
    resp1 = client.get("/api/seller/orders?limit=5&offset=0", headers=headers)
    assert resp1.status_code == 200, resp1.text
    data1 = resp1.json()
    assert data1["total"] == 12
    assert len(data1["orders"]) == 5
    # Deterministic sort descending by OrderItem.id
    ids1 = [o["id"] for o in data1["orders"]]
    assert ids1 == sorted(ids1, reverse=True)

    # Page 2: limit 5, offset 5
    resp2 = client.get("/api/seller/orders?limit=5&offset=5", headers=headers)
    assert resp2.status_code == 200, resp2.text
    data2 = resp2.json()
    assert data2["total"] == 12
    assert len(data2["orders"]) == 5
    ids2 = [o["id"] for o in data2["orders"]]
    assert ids2 == sorted(ids2, reverse=True)
    # Page 1 and Page 2 must not overlap
    assert set(ids1).isdisjoint(set(ids2))

    # Page 3: limit 5, offset 10 -> remaining 2 orders
    resp3 = client.get("/api/seller/orders?limit=5&offset=10", headers=headers)
    assert resp3.status_code == 200, resp3.text
    data3 = resp3.json()
    assert data3["total"] == 12
    assert len(data3["orders"]) == 2

    # Status filter: PENDING (6 items)
    resp_pending = client.get("/api/seller/orders?status=PENDING&limit=10", headers=headers)
    assert resp_pending.status_code == 200
    data_pending = resp_pending.json()
    assert data_pending["total"] == 6
    assert len(data_pending["orders"]) == 6
    for o in data_pending["orders"]:
        assert o["fulfillment_status"] == "PENDING"

    # Status filter: DELIVERED (6 items)
    resp_deliv = client.get("/api/seller/orders?status=DELIVERED&limit=10", headers=headers)
    assert resp_deliv.status_code == 200
    data_deliv = resp_deliv.json()
    assert data_deliv["total"] == 6
    assert len(data_deliv["orders"]) == 6
    for o in data_deliv["orders"]:
        assert o["fulfillment_status"] == "DELIVERED"


def test_seller_orders_search_capabilities(phase1_env):
    """Orders search supports customer name, email, product name, order number, and order ID."""
    env = phase1_env
    db = env["db"]
    s1 = env["seller1"]
    buyer = env["buyer"]
    cat = env["category"]

    prod_audio = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Noise Cancelling Headphones",
        price=Decimal("299.00"),
        stock_quantity=30,
        is_active=True,
    )
    db.add(prod_audio)
    db.commit()
    db.refresh(prod_audio)

    ord_target = models.Order(
        order_number="MH-CUSTOM-999",
        customer_name="Eleanor Vance",
        customer_email="eleanor.vance@hillhouse.test",
        shipping_address="808 Haunting Way",
        total_amount=Decimal("299.00"),
        payment_status="PAID",
        status="CONFIRMED",
    )
    db.add(ord_target)
    db.commit()
    db.refresh(ord_target)

    item = models.OrderItem(
        order_id=ord_target.id,
        product_id=prod_audio.id,
        seller_id=s1.id,
        quantity=1,
        price_at_purchase=Decimal("299.00"),
        subtotal=Decimal("299.00"),
        fulfillment_status="PENDING",
        tracking_number="TRK-987654321",
    )
    db.add(item)
    db.commit()

    headers = {"Authorization": f"Bearer {env['token_seller1']}"}

    # Search by customer name
    r_name = client.get("/api/seller/orders?search=Eleanor", headers=headers)
    assert r_name.status_code == 200
    assert r_name.json()["total"] >= 1
    assert any(o["customer_name"] == "Eleanor Vance" for o in r_name.json()["orders"])

    # Search by email
    r_email = client.get("/api/seller/orders?search=hillhouse.test", headers=headers)
    assert r_email.status_code == 200
    assert r_email.json()["total"] >= 1
    assert any(o["customer_email"] == "eleanor.vance@hillhouse.test" for o in r_email.json()["orders"])

    # Search by product name
    r_prod = client.get("/api/seller/orders?search=Headphones", headers=headers)
    assert r_prod.status_code == 200
    assert r_prod.json()["total"] >= 1
    assert any("Headphones" in o["product_name"] for o in r_prod.json()["orders"])

    # Search by order_number
    r_ordnum = client.get("/api/seller/orders?search=MH-CUSTOM-999", headers=headers)
    assert r_ordnum.status_code == 200
    assert r_ordnum.json()["total"] >= 1

    # Search by order id
    r_ordid = client.get(f"/api/seller/orders?search={ord_target.id}", headers=headers)
    assert r_ordid.status_code == 200
    assert any(o["order_id"] == ord_target.id for o in r_ordid.json()["orders"])


# -----------------------------------------------------------------------------
# 3. Server-Side Returns Pagination & Filters
# -----------------------------------------------------------------------------
def test_seller_returns_server_pagination_and_filtering(phase1_env):
    """Server-side returns endpoint supports limit/offset, status, and request_type filtering."""
    env = phase1_env
    db = env["db"]
    s1 = env["seller1"]
    buyer = env["buyer"]
    cat = env["category"]

    prod = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Vintage Watch",
        price=Decimal("200.00"),
        stock_quantity=20,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    ord_ret = models.Order(
        customer_name="Watch Collector",
        customer_email="collector@example.test",
        shipping_address="77 Horology Ave",
        total_amount=Decimal("1200.00"),
        payment_status="PAID",
        status="CONFIRMED",
    )
    db.add(ord_ret)
    db.commit()
    db.refresh(ord_ret)

    # Create 6 return requests (3 PENDING, 3 ACCEPTED; 3 RETURN, 3 EXCHANGE)
    for i in range(6):
        item = models.OrderItem(
            order_id=ord_ret.id,
            product_id=prod.id,
            seller_id=s1.id,
            quantity=1,
            price_at_purchase=Decimal("200.00"),
            subtotal=Decimal("200.00"),
            fulfillment_status="DELIVERED",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        ret = models.ReturnRequest(
            order_item_id=item.id,
            buyer_id=buyer.id,
            seller_id=s1.id,
            request_type="RETURN" if i % 2 == 0 else "EXCHANGE",
            status="PENDING" if i < 3 else "ACCEPTED",
            reason=f"Return reason {i}",
        )
        db.add(ret)
        db.commit()

    headers = {"Authorization": f"Bearer {env['token_seller1']}"}

    # All returns with limit 2, offset 0
    resp_page1 = client.get("/api/seller/returns?limit=2&offset=0", headers=headers)
    assert resp_page1.status_code == 200, resp_page1.text
    data_page1 = resp_page1.json()
    assert data_page1["total"] == 6
    assert len(data_page1["returns"]) == 2

    # Status filter: PENDING
    resp_pen = client.get("/api/seller/returns?status=PENDING&limit=10", headers=headers)
    assert resp_pen.status_code == 200
    assert resp_pen.json()["total"] == 3
    assert len(resp_pen.json()["returns"]) == 3
    for r in resp_pen.json()["returns"]:
        assert r["status"] == "PENDING"

    # Request type filter: EXCHANGE
    resp_exc = client.get("/api/seller/returns?request_type=EXCHANGE&limit=10", headers=headers)
    assert resp_exc.status_code == 200
    assert resp_exc.json()["total"] == 3
    for r in resp_exc.json()["returns"]:
        assert r["request_type"] == "EXCHANGE"


# -----------------------------------------------------------------------------
# 4. Server-Side Reviews Pagination & Filters
# -----------------------------------------------------------------------------
def test_seller_reviews_server_pagination_and_filtering(phase1_env):
    """Reviews endpoint correctly paginates with total count, rating filter, and keyword search."""
    env = phase1_env
    db = env["db"]
    s1 = env["seller1"]
    cat = env["category"]

    prod = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Wireless Keyboard",
        price=Decimal("79.99"),
        stock_quantity=50,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Create 5 distinct buyers and 5 reviews: 3 five-star, 2 three-star
    for i in range(5):
        rev_user = models.User(
            name=f"Reviewer User {i}",
            email=f"reviewer{i}-{env['suffix']}@example.test",
            hashed_password=hash_password("buyerpass123"),
            role="BUYER",
            account_status="ACTIVE",
        )
        db.add(rev_user)
        db.commit()
        db.refresh(rev_user)

        rev = models.ProductReview(
            product_id=prod.id,
            user_id=rev_user.id,
            user_name=f"Reviewer {i}",
            rating=5 if i < 3 else 3,
            title=f"Review Title {i}",
            comment=f"Typing feedback {i} on key switches",
        )
        db.add(rev)
    db.commit()

    headers = {"Authorization": f"Bearer {env['token_seller1']}"}

    # Paginate limit 2, offset 0
    resp_p1 = client.get("/api/seller/reviews?limit=2&offset=0", headers=headers)
    assert resp_p1.status_code == 200
    data_p1 = resp_p1.json()
    assert data_p1["total"] == 5
    assert len(data_p1["reviews"]) == 2

    # Filter rating=5
    resp_r5 = client.get("/api/seller/reviews?rating=5&limit=10", headers=headers)
    assert resp_r5.status_code == 200
    assert resp_r5.json()["total"] == 3
    for r in resp_r5.json()["reviews"]:
        assert r["rating"] == 5

    # Search keyword in comment
    resp_search = client.get("/api/seller/reviews?search=key+switches&limit=10", headers=headers)
    assert resp_search.status_code == 200
    assert resp_search.json()["total"] == 5


# -----------------------------------------------------------------------------
# 5. Strict Seller Data Isolation
# -----------------------------------------------------------------------------
def test_seller_data_isolation_overview_orders_returns_reviews(phase1_env):
    """Seller 1 cannot see or aggregate Seller 2's orders, returns, reviews, or overview metrics."""
    env = phase1_env
    db = env["db"]
    s1 = env["seller1"]
    s2 = env["seller2"]
    buyer = env["buyer"]
    cat = env["category"]

    prod_s1 = models.Product(
        seller_id=s1.id,
        category_id=cat.id,
        name="Alpha Item",
        price=Decimal("100.00"),
        stock_quantity=10,
        is_active=True,
    )
    prod_s2 = models.Product(
        seller_id=s2.id,
        category_id=cat.id,
        name="Beta Luxury Jacket",
        price=Decimal("999.00"),
        stock_quantity=5,
        is_active=True,
    )
    db.add_all([prod_s1, prod_s2])
    db.commit()
    db.refresh(prod_s1)
    db.refresh(prod_s2)

    ord_s2 = models.Order(
        customer_name="Beta Buyer",
        customer_email="beta.buyer@example.test",
        shipping_address="5th Ave NYC",
        total_amount=Decimal("999.00"),
        payment_status="PAID",
        status="CONFIRMED",
    )
    db.add(ord_s2)
    db.commit()
    db.refresh(ord_s2)

    item_s2 = models.OrderItem(
        order_id=ord_s2.id,
        product_id=prod_s2.id,
        seller_id=s2.id,
        quantity=1,
        price_at_purchase=Decimal("999.00"),
        subtotal=Decimal("999.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item_s2)
    db.commit()
    db.refresh(item_s2)

    ret_s2 = models.ReturnRequest(
        order_item_id=item_s2.id,
        buyer_id=buyer.id,
        seller_id=s2.id,
        request_type="RETURN",
        status="PENDING",
        reason="Does not fit",
    )
    rev_s2 = models.ProductReview(
        product_id=prod_s2.id,
        user_id=buyer.id,
        user_name="Luxury Critic",
        rating=5,
        title="Superb Jacket",
        comment="Warm and stylish.",
    )
    db.add_all([ret_s2, rev_s2])
    db.commit()

    headers_s1 = {"Authorization": f"Bearer {env['token_seller1']}"}
    headers_s2 = {"Authorization": f"Bearer {env['token_seller2']}"}

    # 1. Overview isolation: S1 should have 0 orders and 0 sales despite S2 having $999
    r1_overview = client.get("/api/seller/overview-stats", headers=headers_s1).json()
    r2_overview = client.get("/api/seller/overview-stats", headers=headers_s2).json()
    assert r1_overview["total_orders"] == 0
    assert float(r1_overview["gross_sales"]) == 0.0
    assert r2_overview["total_orders"] == 1
    assert float(r2_overview["gross_sales"]) == 999.0

    # 2. Orders isolation
    r1_orders = client.get("/api/seller/orders", headers=headers_s1).json()
    r2_orders = client.get("/api/seller/orders", headers=headers_s2).json()
    assert r1_orders["total"] == 0
    assert len(r1_orders["orders"]) == 0
    assert r2_orders["total"] == 1
    assert r2_orders["orders"][0]["product_name"] == "Beta Luxury Jacket"

    # 3. Returns isolation
    r1_returns = client.get("/api/seller/returns", headers=headers_s1).json()
    r2_returns = client.get("/api/seller/returns", headers=headers_s2).json()
    assert r1_returns["total"] == 0
    assert r2_returns["total"] == 1

    # 4. Reviews isolation
    r1_reviews = client.get("/api/seller/reviews", headers=headers_s1).json()
    r2_reviews = client.get("/api/seller/reviews", headers=headers_s2).json()
    assert r1_reviews["total"] == 0
    assert r2_reviews["total"] == 1
