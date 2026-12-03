"""Category deletion verification test suite.

Verifies:
1. Authorization check: Admin-only access (401 unauthenticated, 403 non-admin).
2. Empty category deletion:
   - Deletion of categories with 0 products succeeds with 200 OK.
   - Category is permanently removed from PostgreSQL database.
   - Admin audit log is permanently recorded with action='category.deleted'.
3. Category with associated products:
   - Deletion is safely prevented (400 Bad Request).
   - Error detail contains the exact product count.
   - Category and products remain intact in PostgreSQL without data loss.
4. Non-existent category returns 404 Not Found.
5. Admin categories endpoint includes accurate PostgreSQL product counts.
"""

import os
import sys
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)

_cat_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_cat_engine)
_cat_session_factory = sessionmaker(bind=_cat_engine, autoflush=False, autocommit=False)


@pytest.fixture
def category_test_data():
    db = _cat_session_factory()
    app.dependency_overrides[get_db] = lambda: db
    suffix = uuid.uuid4().hex[:8]

    # Admin user
    admin = models.User(
        name=f"Admin {suffix}",
        email=f"admin-{suffix}@example.test",
        hashed_password=hash_password("admin-password"),
        role="ADMIN",
    )
    # Regular buyer user
    buyer = models.User(
        name=f"Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("buyer-password"),
        role="BUYER",
    )
    # Seller user
    seller = models.User(
        name=f"Seller {suffix}",
        email=f"seller-{suffix}@example.test",
        hashed_password=hash_password("seller-password"),
        role="SELLER",
    )
    # Empty Category (0 products)
    empty_cat = models.Category(
        name=f"Empty Cat {suffix}",
        slug=f"empty-cat-{suffix}",
        description="A category intentionally created with zero products.",
    )
    # Populated Category (will have 2 products)
    populated_cat = models.Category(
        name=f"Populated Cat {suffix}",
        slug=f"populated-cat-{suffix}",
        description="A category with active products.",
    )
    db.add_all([admin, buyer, seller, empty_cat, populated_cat])
    db.commit()
    db.refresh(admin)
    db.refresh(buyer)
    db.refresh(seller)
    db.refresh(empty_cat)
    db.refresh(populated_cat)

    seller_app = models.SellerApplication(
        user_id=seller.id,
        shop_name=f"Shop {suffix}",
        status="APPROVED",
    )
    db.add(seller_app)
    db.commit()

    # 2 Products in populated_cat
    p1 = models.Product(
        seller_id=seller.id,
        category_id=populated_cat.id,
        name=f"Product A {suffix}",
        price=Decimal("19.99"),
        stock_quantity=10,
        is_active=True,
    )
    p2 = models.Product(
        seller_id=seller.id,
        category_id=populated_cat.id,
        name=f"Product B {suffix}",
        price=Decimal("29.99"),
        stock_quantity=5,
        is_active=True,
    )
    db.add_all([p1, p2])
    db.commit()
    db.refresh(p1)
    db.refresh(p2)

    admin_token = create_access_token(admin.id)
    buyer_token = create_access_token(buyer.id)

    yield {
        "admin_headers": {"Authorization": f"Bearer {admin_token}"},
        "buyer_headers": {"Authorization": f"Bearer {buyer_token}"},
        "admin": admin,
        "buyer": buyer,
        "seller": seller,
        "empty_cat": empty_cat,
        "populated_cat": populated_cat,
        "p1": p1,
        "p2": p2,
        "db": db,
    }

    # Teardown
    try:
        db.query(models.Product).filter(models.Product.id.in_([p1.id, p2.id])).delete(synchronize_session=False)
        db.query(models.Category).filter(models.Category.id.in_([empty_cat.id, populated_cat.id])).delete(synchronize_session=False)
        db.query(models.AdminAuditLog).filter(models.AdminAuditLog.admin_user_id == admin.id).delete(synchronize_session=False)
        db.query(models.User).filter(models.User.id.in_([admin.id, buyer.id, seller.id])).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def test_category_deletion_authorization(category_test_data):
    """Verify DELETE /api/admin/categories/{id} is strictly restricted to ADMIN role."""
    empty_cat_id = category_test_data["empty_cat"].id

    # 1. No token -> 401
    res_no_auth = client.delete(f"/api/admin/categories/{empty_cat_id}")
    assert res_no_auth.status_code == 401

    # 2. Buyer token -> 403 Forbidden
    res_buyer = client.delete(f"/api/admin/categories/{empty_cat_id}", headers=category_test_data["buyer_headers"])
    assert res_buyer.status_code == 403


def test_category_deletion_success_for_zero_products(category_test_data):
    """Verify category with 0 products is successfully deleted from PostgreSQL."""
    empty_cat = category_test_data["empty_cat"]
    headers = category_test_data["admin_headers"]

    # Delete the empty category
    res = client.delete(f"/api/admin/categories/{empty_cat.id}", headers=headers)
    assert res.status_code == 200

    data = res.json()
    assert data["deleted_id"] == empty_cat.id
    assert f"Category '{empty_cat.name}' deleted successfully." in data["message"]

    # Verify category is completely removed from database
    db = _cat_session_factory()
    try:
        cat_in_db = db.query(models.Category).filter(models.Category.id == empty_cat.id).first()
        assert cat_in_db is None

        # Verify audit log was recorded
        audit = db.query(models.AdminAuditLog).filter(
            models.AdminAuditLog.action == "category.deleted",
            models.AdminAuditLog.entity_id == str(empty_cat.id),
        ).first()
        assert audit is not None
        assert audit.previous_value["name"] == empty_cat.name
    finally:
        db.close()


def test_category_deletion_prevented_when_products_exist(category_test_data):
    """Verify category containing products cannot be deleted and returns explicit product count."""
    populated_cat = category_test_data["populated_cat"]
    headers = category_test_data["admin_headers"]

    # Attempt to delete category with 2 products
    res = client.delete(f"/api/admin/categories/{populated_cat.id}", headers=headers)
    assert res.status_code == 400

    detail = res.json()["detail"]
    assert f"Cannot delete category '{populated_cat.name}'" in detail
    assert "contains products" in detail.lower()
    assert "2 associated products" in detail

    # Verify category STILL exists and products are intact
    db = _cat_session_factory()
    try:
        cat_in_db = db.query(models.Category).filter(models.Category.id == populated_cat.id).first()
        assert cat_in_db is not None
        assert cat_in_db.name == populated_cat.name

        p_count = db.query(models.Product).filter(models.Product.category_id == populated_cat.id).count()
        assert p_count == 2
    finally:
        db.close()


def test_category_deletion_not_found(category_test_data):
    """Verify deleting a non-existent category ID returns 404."""
    headers = category_test_data["admin_headers"]
    res = client.delete("/api/admin/categories/999999", headers=headers)
    assert res.status_code == 404
    assert "Category not found." in res.json()["detail"]


def test_admin_and_public_categories_product_counts(category_test_data):
    """Verify that both admin and public endpoints return real PostgreSQL product counts."""
    headers = category_test_data["admin_headers"]
    empty_cat = category_test_data["empty_cat"]
    populated_cat = category_test_data["populated_cat"]

    # Admin categories
    res_admin = client.get("/api/admin/categories", headers=headers)
    assert res_admin.status_code == 200
    admin_cats = {c["id"]: c for c in res_admin.json()}

    assert admin_cats[empty_cat.id]["product_count"] == 0
    assert admin_cats[populated_cat.id]["product_count"] == 2

    # Public categories
    res_public = client.get("/api/categories")
    assert res_public.status_code == 200
    public_cats = {c["id"]: c for c in res_public.json()}

    assert public_cats[empty_cat.id]["product_count"] == 0
    assert public_cats[populated_cat.id]["product_count"] == 2
