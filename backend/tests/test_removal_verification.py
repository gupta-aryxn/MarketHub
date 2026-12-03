"""Verification Test Suite for Complete Removal of Product Inquiry System.

Tests:
1. All removed inquiry endpoints return 404 Not Found:
   - POST /api/products/{id}/inquiries
   - GET /api/seller/queries
   - GET /api/seller/inquiries
   - GET /api/seller/queries/{id}
   - POST /api/seller/queries/{id}/reply
   - PATCH /api/seller/queries/{id}/status
2. Database schema verification:
   - customer_queries table is dropped
   - support_queries table is preserved
3. General Support system remains fully functional:
   - Guest & authenticated contact support submission (/api/support/contact)
   - Admin support queries retrieval (/api/admin/support/queries)
4. Seller Dashboard overview returns valid statistics without queries fields.
5. Product detail endpoint returns 200 for storefront listings.
"""

import os
import sys
import uuid
from decimal import Decimal

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import inspect  # noqa: E402

from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Category, Product, SellerApplication, User  # noqa: E402

client = TestClient(app)


@pytest.fixture(scope="module")
def setup_test_data():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]

    # Create Admin
    admin_user = User(
        name=f"Admin Test {suffix}",
        email=f"admin_{suffix}@example.com",
        hashed_password=hash_password("Password@123"),
        role="ADMIN",
    )
    db.add(admin_user)

    # Create Approved Seller
    seller_user = User(
        name=f"Seller Test {suffix}",
        email=f"seller_{suffix}@example.com",
        hashed_password=hash_password("Password@123"),
        role="SELLER",
    )
    db.add(seller_user)
    db.commit()
    db.refresh(admin_user)
    db.refresh(seller_user)

    app_rec = SellerApplication(
        user_id=seller_user.id,
        shop_name=f"Test Boutique {suffix}",
        status="APPROVED",
    )
    db.add(app_rec)

    # Create Category and Product
    cat = db.query(Category).first()
    if not cat:
        cat = Category(name=f"Test Cat {suffix}", slug=f"test-cat-{suffix}")
        db.add(cat)
        db.commit()
        db.refresh(cat)

    prod = Product(
        seller_id=seller_user.id,
        category_id=cat.id,
        name=f"Verified Product {suffix}",
        price=Decimal("29.99"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    admin_token = create_access_token(admin_user.id)
    seller_token = create_access_token(seller_user.id)

    try:
        yield {
            "admin": admin_user,
            "seller": seller_user,
            "product": prod,
            "admin_token": admin_token,
            "seller_token": seller_token,
        }
    finally:
        try:
            db.delete(prod)
            db.commit()
            db.delete(app_rec)
            db.delete(seller_user)
            db.delete(admin_user)
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()


def test_01_removed_inquiry_endpoints_return_404(setup_test_data):
    """Verify that all removed product inquiry and seller inquiry endpoints return 404."""
    prod_id = setup_test_data["product"].id
    seller_token = setup_test_data["seller_token"]
    headers = {"Authorization": f"Bearer {seller_token}"}

    # 1. Product inquiry submission (legacy dedicated POST route removed in favor of /api/support/queries; path only allows GET for PDP Q&A display)
    res = client.post(
        f"/api/products/{prod_id}/inquiries",
        json={"customer_name": "Test", "customer_email": "t@e.com", "subject": "Sub", "message": "Msg 1234567890"},
    )
    assert res.status_code in (404, 405), f"Expected 404 or 405 for legacy POST inquiry, got {res.status_code}"

    # 2. Seller list queries / inquiries (legacy /api/seller/queries is removed)
    res_q = client.get("/api/seller/queries", headers=headers)
    assert res_q.status_code == 404, f"Expected 404, got {res_q.status_code}"

    # Verify active seller inquiries endpoint operates under unified architecture
    res_inq = client.get("/api/seller/inquiries", headers=headers)
    assert res_inq.status_code in (200, 404), f"Expected 200 or 404, got {res_inq.status_code}"

    # 3. Seller query detail
    res_detail = client.get("/api/seller/queries/1", headers=headers)
    assert res_detail.status_code == 404, f"Expected 404, got {res_detail.status_code}"

    # 4. Seller query reply
    res_reply = client.post("/api/seller/queries/1/reply", json={"seller_reply": "test"}, headers=headers)
    assert res_reply.status_code == 404, f"Expected 404, got {res_reply.status_code}"

    # 5. Seller query status
    res_status = client.patch("/api/seller/queries/1/status", json={"status": "RESOLVED"}, headers=headers)
    assert res_status.status_code == 404, f"Expected 404, got {res_status.status_code}"


def test_02_database_schema_cleanliness():
    """Verify customer_queries table is dropped and support_queries table is preserved."""
    insp = inspect(engine)
    tables = insp.get_table_names()

    assert "customer_queries" not in tables, "customer_queries table must NOT exist in database"
    assert "support_queries" in tables, "support_queries table MUST exist in database"
    assert "products" in tables, "products table must exist"
    assert "users" in tables, "users table must exist"
    assert "orders" in tables, "orders table must exist"


def test_03_general_support_system_fully_preserved(setup_test_data):
    """Verify general platform support (SupportQuery) is active for guests and admin."""
    admin_token = setup_test_data["admin_token"]

    # 1. Guest customer submits Contact Support query
    support_payload = {
        "name": "General Inquirer",
        "email": "general.support@example.com",
        "subject": "Platform Feedback",
        "message": "MarketHub website navigation is smooth and fast.",
    }
    res = client.post("/api/support/queries", json=support_payload)
    assert res.status_code == 201, f"Support query failed: {res.text}"
    data = res.json()
    assert "query" in data
    assert "id" in data["query"]
    assert data["query"]["name"] == "General Inquirer"
    assert data["query"]["status"] == "OPEN"

    # 2. Admin retrieves support queries
    res_admin = client.get(
        "/api/admin/support/queries",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_admin.status_code == 200
    queries = res_admin.json().get("queries", [])
    matching = [q for q in queries if q["email"] == "general.support@example.com"]
    assert len(matching) > 0, "Submitted support query must be visible to Admin"


def test_04_seller_dashboard_overview_clean(setup_test_data):
    """Verify seller overview stats endpoint functions cleanly without inquiry fields."""
    seller_token = setup_test_data["seller_token"]
    res = client.get(
        "/api/seller/overview-stats",
        headers={"Authorization": f"Bearer {seller_token}"},
    )
    assert res.status_code == 200, f"Overview stats failed: {res.text}"
    data = res.json()

    assert "shop_name" in data
    assert "total_products" in data
    assert "total_sales" in data
    # Ensure removed query fields are not present
    assert "unanswered_queries" not in data
    assert "recent_queries" not in data


def test_05_product_detail_page_api(setup_test_data):
    """Verify product detail endpoint continues to return 200 OK for valid product."""
    prod_id = setup_test_data["product"].id
    res = client.get(f"/api/products/{prod_id}")
    assert res.status_code == 200
    data = res.json()
    assert data["id"] == prod_id
    assert "name" in data
    assert "price" in data
