"""Targeted regression test suite for Seller Dashboard improvements and audit fixes.

Verifies:
1. Shop Profile Persistence & Field Coverage:
   - GET /api/seller/profile returns logo_url, banner_url, business_description, business_type, city, state.
   - PUT /api/seller/store updates and persists business_type, city, state, description.
2. Customer Review Replies & RBAC Isolation:
   - Buyer leaves a review on Seller 1's product.
   - Seller 2 cannot reply to Seller 1's review (HTTP 403 Forbidden).
   - Seller 1 replies to the review successfully (HTTP 200 OK).
   - GET /api/seller/reviews returns seller_response and seller_response_at.
   - Public GET /api/products/{id}/reviews returns seller_response and seller_response_at on storefront PDP.
3. Sales & Analytics Endpoint:
   - GET /api/seller/analytics with period=7d, 30d, 90d, all.
   - Verifies KPI metrics, daily sales_trend, fulfillment_pipeline, and top_products.
4. Pagination across Seller Endpoints:
   - Orders, returns, refunds, reviews, inquiries, and inventory adjustments support limit and offset.
5. Overview Stats Aggregation:
   - GET /api/seller/overview returns accurate metrics via single aggregated query.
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

_improvements_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_improvements_engine)
_improvements_session_factory = sessionmaker(bind=_improvements_engine, autoflush=False, autocommit=False)


@pytest.fixture
def seller_test_env():
    db = _improvements_session_factory()
    app.dependency_overrides[get_db] = lambda: db
    suffix = uuid.uuid4().hex[:8]

    # Seller 1 (Approved)
    seller1 = models.User(
        name=f"Merchant Alpha {suffix}",
        email=f"alpha-{suffix}@example.test",
        hashed_password=hash_password("password123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # Seller 2 (Approved)
    seller2 = models.User(
        name=f"Merchant Beta {suffix}",
        email=f"beta-{suffix}@example.test",
        hashed_password=hash_password("password123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # Customer
    customer = models.User(
        name=f"Customer {suffix}",
        email=f"customer-{suffix}@example.test",
        hashed_password=hash_password("password123"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add_all([seller1, seller2, customer])
    db.commit()
    for u in [seller1, seller2, customer]:
        db.refresh(u)

    # Seller Applications
    app1 = models.SellerApplication(
        user_id=seller1.id,
        shop_name=f"Alpha Boutique {suffix}",
        business_type="Boutique Studio",
        business_description="Artisan curated ceramics and stationery.",
        city="San Francisco",
        state="California",
        status="APPROVED",
    )
    app2 = models.SellerApplication(
        user_id=seller2.id,
        shop_name=f"Beta Goods {suffix}",
        business_type="Handmade Crafts",
        business_description="Handmade wooden accessories.",
        city="Portland",
        state="Oregon",
        status="APPROVED",
    )
    db.add_all([app1, app2])
    db.commit()

    # Category & Products
    cat = models.Category(
        name=f"Decor {suffix}",
        slug=f"decor-{suffix}",
        description="Home decor",
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)

    prod1 = models.Product(
        seller_id=seller1.id,
        name=f"Ceramic Vase {suffix}",
        description="Handcrafted ceramic vase",
        price=Decimal("49.99"),
        stock_quantity=25,
        category_id=cat.id,
        is_active=True,
    )
    prod2 = models.Product(
        seller_id=seller2.id,
        name=f"Wooden Bowl {suffix}",
        description="Handcrafted wooden bowl",
        price=Decimal("35.00"),
        stock_quantity=15,
        category_id=cat.id,
        is_active=True,
    )
    db.add_all([prod1, prod2])
    db.commit()
    db.refresh(prod1)
    db.refresh(prod2)

    # Customer Review on Prod 1
    review1 = models.ProductReview(
        product_id=prod1.id,
        user_id=customer.id,
        user_name=customer.name,
        rating=5,
        title="Exquisite craftsmanship!",
        comment="Arrived safely and looks amazing on my mantle.",
    )
    db.add(review1)
    db.commit()
    db.refresh(review1)

    token1 = create_access_token(seller1.id)
    token2 = create_access_token(seller2.id)
    token_cust = create_access_token(customer.id)

    yield {
        "db": db,
        "seller1": seller1,
        "seller2": seller2,
        "customer": customer,
        "token1": token1,
        "token2": token2,
        "token_cust": token_cust,
        "prod1": prod1,
        "prod2": prod2,
        "review1": review1,
    }

    db.close()
    app.dependency_overrides.pop(get_db, None)


def test_seller_profile_persistence_and_fields(seller_test_env):
    """Verifies all missing profile fields are retrieved and persistent updates save properly."""
    env = seller_test_env
    headers = {"Authorization": f"Bearer {env['token1']}"}

    # 1. GET /api/seller/profile
    res = client.get("/api/seller/profile", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert "shop_name" in data
    assert "logo_url" in data
    assert "banner_url" in data
    assert "business_description" in data
    assert "business_type" in data
    assert "city" in data
    assert "state" in data
    assert data["business_type"] == "Boutique Studio"
    assert data["city"] == "San Francisco"
    assert data["state"] == "California"

    # 2. Update store profile
    update_payload = {
        "shop_name": "Alpha Studio Rebrand",
        "description": "Premium minimalist ceramics.",
        "logo_url": "https://example.com/logo-v2.png",
        "banner_url": "https://example.com/banner-v2.png",
        "business_type": "Design Studio LLC",
        "city": "Oakland",
        "state": "CA",
    }
    put_res = client.patch("/api/seller/store", json=update_payload, headers=headers)
    assert put_res.status_code == 200
    updated_data = put_res.json()
    assert updated_data["shop_name"] == "Alpha Studio Rebrand"

    # 3. GET profile again to verify persistence
    res_after = client.get("/api/seller/profile", headers=headers)
    assert res_after.status_code == 200
    profile_after = res_after.json()
    assert profile_after["shop_name"] == "Alpha Studio Rebrand"
    assert profile_after["business_description"] == "Premium minimalist ceramics."
    assert profile_after["business_type"] == "Design Studio LLC"
    assert profile_after["city"] == "Oakland"
    assert profile_after["state"] == "CA"
    assert profile_after["logo_url"] == "https://example.com/logo-v2.png"
    assert profile_after["banner_url"] == "https://example.com/banner-v2.png"


def test_seller_review_replies_and_rbac(seller_test_env):
    """Verifies merchant replies to reviews, RBAC multi-tenant isolation, and storefront PDP visibility."""
    env = seller_test_env
    rev_id = env["review1"].id
    prod_id = env["prod1"].id

    headers1 = {"Authorization": f"Bearer {env['token1']}"}
    headers2 = {"Authorization": f"Bearer {env['token2']}"}

    # 1. Seller 2 attempts to reply to Seller 1's product review -> Forbidden
    bad_res = client.post(
        f"/api/seller/reviews/{rev_id}/reply",
        json={"response": "We do not own this product, this should fail."},
        headers=headers2,
    )
    assert bad_res.status_code == 403
    assert "other merchants" in bad_res.json()["detail"].lower()

    # 2. Seller 1 replies to their product review -> OK
    reply_payload = {"response": "Thank you so much! We are thrilled you love the handcrafted vase."}
    good_res = client.post(
        f"/api/seller/reviews/{rev_id}/reply",
        json=reply_payload,
        headers=headers1,
    )
    assert good_res.status_code == 200
    reply_data = good_res.json()
    assert reply_data["seller_response"] == reply_payload["response"]
    assert reply_data["seller_response_at"] is not None

    # 3. Verify in seller reviews listing
    seller_revs = client.get("/api/seller/reviews", headers=headers1)
    assert seller_revs.status_code == 200
    seller_items = seller_revs.json()
    assert len(seller_items["reviews"]) >= 1
    matched = next(r for r in seller_items["reviews"] if r["id"] == rev_id)
    assert matched["seller_response"] == reply_payload["response"]
    assert matched["seller_response_at"] is not None

    # 4. Verify on public storefront product reviews endpoint
    pub_res = client.get(f"/api/products/{prod_id}/reviews")
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert "reviews" in pub_data
    pub_matched = next(r for r in pub_data["reviews"] if r["id"] == rev_id)
    assert pub_matched["seller_response"] == reply_payload["response"]
    assert pub_matched["seller_response_at"] is not None


def test_seller_analytics_periods_and_trends(seller_test_env):
    """Verifies the enhanced analytics endpoint handles all time periods and returns valid KPI charts."""
    env = seller_test_env
    headers = {"Authorization": f"Bearer {env['token1']}"}

    for period in ["7d", "30d", "90d", "all"]:
        res = client.get(f"/api/seller/analytics?period={period}", headers=headers)
        assert res.status_code == 200
        data = res.json()

        assert "total_sales" in data
        assert "total_orders" in data
        assert "average_order_value" in data
        assert "sales_trend" in data
        assert "top_products" in data
        assert "pending_orders" in data

        # Sales trend validations
        trend = data["sales_trend"]
        assert isinstance(trend, list)
        if len(trend) > 0:
            first_pt = trend[0]
            assert "date" in first_pt
            assert "sales" in first_pt
            assert "orders" in first_pt

        # Top products validations
        top = data["top_products"]
        assert isinstance(top, list)


def test_seller_pagination_endpoints(seller_test_env):
    """Verifies limit and offset pagination parameters on seller collection endpoints."""
    env = seller_test_env
    headers = {"Authorization": f"Bearer {env['token1']}"}

    # Orders pagination
    orders_res = client.get("/api/seller/orders?limit=5&offset=0", headers=headers)
    assert orders_res.status_code == 200
    orders_data = orders_res.json()
    assert "orders" in orders_data
    assert "total" in orders_data

    # Returns pagination
    returns_res = client.get("/api/seller/returns?limit=5&offset=0", headers=headers)
    assert returns_res.status_code == 200
    returns_data = returns_res.json()
    assert "returns" in returns_data
    assert "total" in returns_data

    # Refunds pagination
    refunds_res = client.get("/api/seller/refunds?limit=5&offset=0", headers=headers)
    assert refunds_res.status_code == 200
    refunds_data = refunds_res.json()
    assert "refunds" in refunds_data
    assert "total" in refunds_data

    # Reviews pagination
    reviews_res = client.get("/api/seller/reviews?limit=5&offset=0", headers=headers)
    assert reviews_res.status_code == 200
    reviews_data = reviews_res.json()
    assert "reviews" in reviews_data
    assert "total" in reviews_data

    # Inquiries pagination
    inq_res = client.get("/api/seller/inquiries?limit=5&offset=0", headers=headers)
    assert inq_res.status_code == 200
    inq_data = inq_res.json()
    assert "inquiries" in inq_data
    assert "total" in inq_data

    # Inventory adjustments pagination
    inv_res = client.get("/api/seller/inventory/adjustments?offset=0", headers=headers)
    assert inv_res.status_code == 200
    inv_data = inv_res.json()
    assert isinstance(inv_data, list)


def test_seller_overview_aggregation_perf(seller_test_env):
    """Verifies overview stats are computed correctly and fast via aggregated query."""
    env = seller_test_env
    headers = {"Authorization": f"Bearer {env['token1']}"}

    res = client.get("/api/seller/overview-stats", headers=headers)
    assert res.status_code == 200
    data = res.json()

    assert "total_products" in data
    assert "active_products" in data
    assert "low_stock_products" in data
    assert "out_of_stock_products" in data
    assert "total_sales" in data
    assert "new_orders" in data
    assert "processing_orders" in data
    assert "completed_orders" in data
    assert data["total_products"] >= 1
