import os
import sys
import uuid
from decimal import Decimal

# Ensure backend directory is in sys.path and test isolation is active
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

if "TESTING" not in os.environ:
    os.environ["TESTING"] = "true"
if "DATABASE_URL" not in os.environ or "markethub" in os.environ.get("DATABASE_URL", "").lower():
    if os.environ.get("ALLOW_OPERATIONAL_DB_TESTING") != "true":
        os.environ["DATABASE_URL"] = "sqlite:///./test_temp.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import Base, engine, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402

Base.metadata.create_all(bind=engine)


client = TestClient(fastapi_app)


@pytest.fixture
def pagination_data():
    connection = engine.connect()
    transaction = connection.begin()
    TestSession = sessionmaker(bind=connection, autocommit=False, autoflush=False)
    db = TestSession()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    fastapi_app.dependency_overrides[get_db] = override_get_db

    suffix = uuid.uuid4().hex[:10]
    admin = models.User(name="Audit Admin", email=f"admin-{suffix}@example.test", hashed_password=hash_password("test-password"), role="ADMIN")
    buyer = models.User(name="Audit Buyer", email=f"buyer-{suffix}@example.test", hashed_password=hash_password("test-password"), role="BUYER")
    other_buyer = models.User(name="Other Buyer", email=f"other-{suffix}@example.test", hashed_password=hash_password("test-password"), role="BUYER")
    seller = models.User(name="Audit Seller", email=f"seller-{suffix}@example.test", hashed_password=hash_password("test-password"), role="SELLER")
    other_seller = models.User(name="Other Seller", email=f"other-seller-{suffix}@example.test", hashed_password=hash_password("test-password"), role="SELLER")
    category = models.Category(name=f"Audit Category {suffix}", slug=f"audit-category-{suffix}")
    db.add_all([admin, buyer, other_buyer, seller, other_seller, category])
    db.flush()
    applications = [
        models.SellerApplication(user_id=seller.id, shop_name=f"Audit Shop {suffix}", status="APPROVED"),
        models.SellerApplication(user_id=other_seller.id, shop_name=f"Other Shop {suffix}", status="APPROVED"),
        models.SellerApplication(user_id=buyer.id, shop_name=f"Pending Shop {suffix}", status="PENDING"),
        models.SellerApplication(user_id=other_buyer.id, shop_name=f"Draft Shop {suffix}", status="DRAFT"),
    ]
    db.add_all(applications)
    db.flush()
    products = [
        models.Product(seller_id=seller.id, category_id=category.id, name=f"Audit In Stock {suffix}", sku=f"IN-{suffix}", price=Decimal("10"), stock_quantity=20),
        models.Product(seller_id=seller.id, category_id=category.id, name=f"Audit Low Stock {suffix}", sku=f"LOW-{suffix}", price=Decimal("11"), stock_quantity=3),
        models.Product(seller_id=seller.id, category_id=category.id, name=f"Audit Low Stock Two {suffix}", sku=f"LOW2-{suffix}", price=Decimal("11"), stock_quantity=2),
        models.Product(seller_id=seller.id, category_id=category.id, name=f"Audit Low Stock Three {suffix}", sku=f"LOW3-{suffix}", price=Decimal("11"), stock_quantity=1),
        models.Product(seller_id=seller.id, category_id=category.id, name=f"Audit Out Stock {suffix}", sku=f"OUT-{suffix}", price=Decimal("12"), stock_quantity=0),
        models.Product(seller_id=seller.id, category_id=category.id, name=f"Audit Out Stock Two {suffix}", sku=f"OUT2-{suffix}", price=Decimal("12"), stock_quantity=0),
        models.Product(seller_id=other_seller.id, category_id=category.id, name=f"Other Stock {suffix}", sku=f"OTHER-{suffix}", price=Decimal("13"), stock_quantity=0),
    ]
    db.add_all(products)
    orders = [
        models.Order(order_number=f"P1-{suffix}-{i}", buyer_id=buyer.id, customer_name=buyer.name, customer_email=buyer.email, shipping_address="Test", total_amount=Decimal("10"))
        for i in range(3)
    ]
    foreign_order = models.Order(order_number=f"P1-OTHER-{suffix}", buyer_id=other_buyer.id, customer_name=other_buyer.name, customer_email=other_buyer.email, shipping_address="Test", total_amount=Decimal("10"))
    db.add_all(orders + [foreign_order])
    db.flush()
    data = {
        "suffix": suffix,
        "buyer_headers": {"Authorization": f"Bearer {create_access_token(buyer.id)}"},
        "other_buyer_headers": {"Authorization": f"Bearer {create_access_token(other_buyer.id)}"},
        "seller_headers": {"Authorization": f"Bearer {create_access_token(seller.id)}"},
        "other_seller_headers": {"Authorization": f"Bearer {create_access_token(other_seller.id)}"},
        "admin_headers": {"Authorization": f"Bearer {create_access_token(admin.id)}"},
        "buyer_id": buyer.id,
        "seller_id": seller.id,
        "user_ids": [admin.id, buyer.id, other_buyer.id, seller.id, other_seller.id],
        "category_id": category.id,
        "product_ids": [p.id for p in products],
        "other_product_id": products[-1].id,
        "order_ids": [o.id for o in orders + [foreign_order]],
        "application_ids": [a.id for a in applications],
    }
    try:
        yield data
    finally:
        db.close()
        transaction.rollback()
        connection.close()
        fastapi_app.dependency_overrides.pop(get_db, None)


def test_buyer_order_history_paginates_and_is_scoped(pagination_data):
    headers = pagination_data["buyer_headers"]
    first = client.get("/api/orders", params={"page": 1, "limit": 2}, headers=headers)
    second = client.get("/api/orders", params={"page": 2, "limit": 2}, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == 3
    assert first.json()["page"] == 1
    assert first.json()["limit"] == 2
    assert first.json()["total_pages"] == 2
    assert len(first.json()["orders"]) == 2
    assert len(second.json()["orders"]) == 1
    assert not ({o["id"] for o in first.json()["orders"]} & {o["id"] for o in second.json()["orders"]})
    assert all(o["buyer_id"] == pagination_data["buyer_id"] for o in first.json()["orders"] + second.json()["orders"])
    empty = client.get("/api/orders", params={"page": 3, "limit": 2}, headers=headers)
    assert empty.status_code == 200 and empty.json()["orders"] == [] and empty.json()["total"] == 3
    assert client.get("/api/orders", params={"page": 0}, headers=headers).status_code == 422


def test_seller_inventory_filters_pagination_and_ownership(pagination_data):
    headers = pagination_data["seller_headers"]
    first = client.get("/api/seller/inventory", params={"page": 1, "limit": 1}, headers=headers)
    second = client.get("/api/seller/inventory", params={"page": 2, "limit": 1}, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == 6
    assert first.json()["all_total"] == 6
    assert len(first.json()["inventory"]) == len(second.json()["inventory"]) == 1
    assert first.json()["inventory"][0]["id"] != second.json()["inventory"][0]["id"]
    low = client.get("/api/seller/inventory", params={"stock_status": "LOW_STOCK", "limit": 1, "page": 1}, headers=headers)
    low_second = client.get("/api/seller/inventory", params={"stock_status": "LOW_STOCK", "limit": 1, "page": 2}, headers=headers)
    out = client.get("/api/seller/inventory", params={"stock_status": "OUT_OF_STOCK"}, headers=headers)
    assert low.status_code == low_second.status_code == 200 and low.json()["total"] == 3
    assert low.json()["inventory"][0]["is_low_stock"] and low_second.json()["inventory"][0]["is_low_stock"]
    assert low.json()["inventory"][0]["id"] != low_second.json()["inventory"][0]["id"]
    assert out.status_code == 200 and out.json()["total"] == 2 and out.json()["inventory"][0]["is_out_of_stock"]
    search = client.get("/api/seller/inventory", params={"search": pagination_data["suffix"], "stock_status": "LOW_STOCK"}, headers=headers)
    assert search.status_code == 200 and search.json()["total"] == 3
    invalid = client.get("/api/seller/inventory", params={"stock_status": "BROKEN"}, headers=headers)
    assert invalid.status_code == 400
    empty = client.get("/api/seller/inventory", params={"page": 1000}, headers=headers)
    assert empty.status_code == 200 and empty.json()["inventory"] == [] and empty.json()["total"] == 6
    assert client.get("/api/seller/inventory", params={"page": 0}, headers=headers).status_code == 422
    foreign_seller = client.get("/api/seller/inventory", headers=pagination_data["other_seller_headers"])
    assert foreign_seller.status_code == 200 and foreign_seller.json()["total"] == 1
    assert foreign_seller.json()["inventory"][0]["id"] == pagination_data["other_product_id"]
    assert client.get("/api/seller/inventory", headers=pagination_data["other_buyer_headers"]).status_code == 403


def test_admin_applications_pagination_filters_and_authorization(pagination_data):
    headers = pagination_data["admin_headers"]
    first = client.get("/api/admin/seller-applications", params={"status": "ALL", "limit": 2, "offset": 0}, headers=headers)
    second = client.get("/api/admin/seller-applications", params={"status": "ALL", "limit": 2, "offset": 2}, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] >= 3  # ALL includes all applications (DRAFT, PENDING, APPROVED, REJECTED).
    assert first.json()["count"] == 2 and second.json()["count"] == 2
    assert first.json()["offset"] == 0 and second.json()["offset"] == 2
    assert not ({a["id"] for a in first.json()["applications"]} & {a["id"] for a in second.json()["applications"]})
    pending = client.get("/api/admin/seller-applications", params={"status": "PENDING"}, headers=headers)
    assert pending.status_code == 200 and pending.json()["total"] >= 1
    empty_page = client.get("/api/admin/seller-applications", params={"status": "ALL", "offset": 999999}, headers=headers)
    assert empty_page.status_code == 200 and empty_page.json()["applications"] == []
    assert client.get("/api/admin/seller-applications", params={"limit": 101}, headers=headers).status_code == 422
    empty = client.get("/api/admin/seller-applications", params={"status": "REJECTED", "offset": 999999}, headers=headers)
    assert empty.status_code == 200 and empty.json()["applications"] == [] and empty.json()["total"] >= 0
    assert client.get("/api/admin/seller-applications", headers=pagination_data["buyer_headers"]).status_code == 403
    assert client.get("/api/admin/seller-applications").status_code == 401
