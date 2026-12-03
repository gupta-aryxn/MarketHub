import os
import sys
import uuid
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture
def seller_management_data():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:10]
    admin = models.User(
        name=f"Admin {suffix}",
        email=f"admin-{suffix}@example.test",
        hashed_password=hash_password("seller-management-test-password"),
        role="ADMIN",
    )
    pending_seller = models.User(
        name=f"Seller Z {suffix}",
        email=f"seller-z-{suffix}@example.test",
        hashed_password=hash_password("seller-management-test-password"),
        role="SELLER",
        created_at=datetime(2024, 2, 1),
    )
    approved_seller = models.User(
        name=f"Seller A {suffix}",
        email=f"seller-a-{suffix}@example.test",
        hashed_password=hash_password("seller-management-test-password"),
        role="SELLER",
        created_at=datetime(2024, 1, 1),
    )
    buyer = models.User(
        name=f"Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("seller-management-test-password"),
        role="BUYER",
    )
    category = models.Category(
        name=f"Seller Management {suffix}",
        slug=f"seller-management-{suffix}",
    )
    db.add_all([admin, pending_seller, approved_seller, buyer, category])
    db.flush()

    pending_application = models.SellerApplication(
        user_id=pending_seller.id,
        shop_name=f"Pending Shop {suffix}",
        status="PENDING",
        business_type="Individual",
        business_description="Pending application test profile",
    )
    approved_application = models.SellerApplication(
        user_id=approved_seller.id,
        shop_name=f"Approved Shop {suffix}",
        status="APPROVED",
    )
    product = models.Product(
        seller_id=approved_seller.id,
        category_id=category.id,
        name=f"Product {suffix}",
        price=Decimal("12.50"),
        stock_quantity=3,
    )
    db.add_all([pending_application, approved_application, product])
    db.flush()

    order = models.Order(
        order_number=f"SM-{suffix}",
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="Test address",
        total_amount=Decimal("12.50"),
    )
    db.add(order)
    db.flush()
    order_item = models.OrderItem(
        order_id=order.id,
        product_id=product.id,
        seller_id=approved_seller.id,
        quantity=1,
        price_at_purchase=Decimal("12.50"),
    )
    db.add(order_item)
    db.commit()

    data = {
        "suffix": suffix,
        "admin_headers": {
            "Authorization": f"Bearer {create_access_token(admin.id)}"
        },
        "pending_seller_id": pending_seller.id,
        "approved_seller_id": approved_seller.id,
        "product_id": product.id,
        "order_id": order.id,
        "user_ids": [admin.id, pending_seller.id, approved_seller.id, buyer.id],
        "application_ids": [pending_application.id, approved_application.id],
        "category_id": category.id,
    }

    try:
        yield data
    finally:
        db.query(models.OrderItem).filter(models.OrderItem.order_id == order.id).delete(
            synchronize_session=False
        )
        db.query(models.Order).filter(models.Order.id == order.id).delete(
            synchronize_session=False
        )
        db.query(models.Product).filter(models.Product.id == product.id).delete(
            synchronize_session=False
        )
        db.query(models.SellerApplication).filter(
            models.SellerApplication.id.in_(data["application_ids"])
        ).delete(synchronize_session=False)
        db.query(models.User).filter(models.User.id.in_(data["user_ids"])).delete(
            synchronize_session=False
        )
        db.query(models.Category).filter(models.Category.id == category.id).delete(
            synchronize_session=False
        )
        db.commit()
        db.close()


def test_admin_seller_search_filters_counts_and_scoped_catalogs(seller_management_data):
    headers = seller_management_data["admin_headers"]
    suffix = seller_management_data["suffix"]

    stats_response = client.get("/api/admin/stats", headers=headers)
    assert stats_response.status_code == 200
    assert stats_response.json()["overview"]["active_sellers"] >= 1

    users_response = client.get(
        "/api/admin/users",
        params={"role": "SELLER", "search": suffix, "sort_by": "name_asc", "limit": 10},
        headers=headers,
    )
    assert users_response.status_code == 200
    users = users_response.json()["users"]
    assert [user["name"] for user in users] == sorted(user["name"] for user in users)
    approved = next(user for user in users if user["application_status"] == "APPROVED")
    pending = next(user for user in users if user["application_status"] == "PENDING")
    assert approved["product_count"] == 1
    assert approved["order_count"] == 1
    assert pending["business_type"] == "Individual"
    assert "pan_number" not in pending

    paged_response = client.get(
        "/api/admin/users",
        params={
            "role": "SELLER",
            "search": suffix,
            "sort_by": "registered_desc",
            "limit": 1,
            "offset": 1,
        },
        headers=headers,
    )
    assert paged_response.status_code == 200
    assert paged_response.json()["total"] == 2
    assert paged_response.json()["users"][0]["id"] == approved["id"]

    pending_response = client.get(
        "/api/admin/users",
        params={
            "role": "SELLER",
            "search": suffix,
            "application_status": "PENDING",
        },
        headers=headers,
    )
    assert pending_response.status_code == 200
    assert pending_response.json()["total"] == 1

    product_response = client.get(
        "/api/admin/products",
        params={"seller_id": seller_management_data["approved_seller_id"]},
        headers=headers,
    )
    assert product_response.status_code == 200
    assert [product["id"] for product in product_response.json()["products"]] == [
        seller_management_data["product_id"]
    ]

    order_response = client.get(
        "/api/admin/orders",
        params={"seller_id": seller_management_data["approved_seller_id"]},
        headers=headers,
    )
    assert order_response.status_code == 200
    assert order_response.json()["total"] == 1
    assert order_response.json()["orders"][0]["id"] == seller_management_data["order_id"]

    empty_orders_response = client.get(
        "/api/admin/orders",
        params={"seller_id": seller_management_data["pending_seller_id"]},
        headers=headers,
    )
    assert empty_orders_response.status_code == 200
    assert empty_orders_response.json()["total"] == 0
