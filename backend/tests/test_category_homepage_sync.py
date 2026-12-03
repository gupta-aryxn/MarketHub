"""Targeted tests for Admin Category creation, deletion, validation, and Public Categories synchronization."""

import os
import sys
import uuid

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

_sync_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_sync_engine)
_sync_session_factory = sessionmaker(bind=_sync_engine, autoflush=False, autocommit=False)

# Seed standard categories for public tests
with _sync_session_factory() as _init_db:
    for idx, (cname, cslug) in enumerate([
        ("Footwear", "footwear"),
        ("Apparel", "apparel"),
        ("Accessories", "accessories"),
        ("Electronics", "electronics"),
        ("Home & Living", "home-and-living"),
    ], start=1):
        _init_db.add(models.Category(id=idx, name=cname, slug=cslug))
    _init_db.commit()

@pytest.fixture(autouse=True)
def sync_db_override():
    app.dependency_overrides[get_db] = lambda: _sync_session_factory()
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def admin_auth_fixture():
    db = _sync_session_factory()
    suffix = uuid.uuid4().hex[:8]
    admin = models.User(
        name=f"Cat Admin {suffix}",
        email=f"admin-{suffix}@example.test",
        hashed_password=hash_password("admin-test-password"),
        role="ADMIN",
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    token = create_access_token(admin.id)
    headers = {"Authorization": f"Bearer {token}"}

    created_cat_ids = []

    yield {
        "admin": admin,
        "token": token,
        "headers": headers,
        "db": db,
        "created_cat_ids": created_cat_ids,
    }

    # Clean up test categories
    for cat_id in created_cat_ids:
        try:
            db.query(models.Product).filter(models.Product.category_id == cat_id).delete()
            db.query(models.Category).filter(models.Category.id == cat_id).delete()
            db.commit()
        except Exception:
            db.rollback()

    # Clean up test admin
    try:
        db.query(models.AdminAuditLog).filter(models.AdminAuditLog.admin_user_id == admin.id).delete()
        db.delete(admin)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def test_public_categories_endpoint_unauthenticated():
    """Verify GET /api/categories and /api/public/categories are public and return categories."""
    res = client.get("/api/categories")
    assert res.status_code == 200
    cats = res.json()
    assert isinstance(cats, list)
    assert len(cats) >= 5

    # Check structure
    first = cats[0]
    assert "id" in first
    assert "name" in first
    assert "slug" in first

    # Alias /api/public/categories
    alias_res = client.get("/api/public/categories")
    assert alias_res.status_code == 200
    assert len(alias_res.json()) == len(cats)


def test_admin_category_lifecycle_and_homepage_sync(admin_auth_fixture):
    """Trace complete flow: Creation -> Public API Reflection -> Duplicate Rejection -> Update -> Deletion."""
    headers = admin_auth_fixture["headers"]
    suffix = uuid.uuid4().hex[:6]

    cat_name = f"Outdoor Living {suffix}"
    cat_slug = f"outdoor-living-{suffix}"
    cat_desc = "Patio and garden accessories."
    cat_img = "https://images.unsplash.com/photo-outdoor-test?auto=format"

    # 1. Unauthenticated creation must be rejected
    unauth_res = client.post("/api/admin/categories", json={"name": cat_name, "slug": cat_slug})
    assert unauth_res.status_code in (401, 403)

    # 2. Admin creates category
    create_res = client.post(
        "/api/admin/categories",
        headers=headers,
        json={
            "name": cat_name,
            "slug": cat_slug,
            "description": cat_desc,
            "image_url": cat_img,
        },
    )
    assert create_res.status_code == 201
    created_data = create_res.json()
    assert created_data["name"] == cat_name
    assert created_data["slug"] == cat_slug
    assert created_data["description"] == cat_desc
    assert created_data["image_url"] == cat_img
    cat_id = created_data["id"]
    admin_auth_fixture["created_cat_ids"].append(cat_id)

    # 3. Duplicate creation must be rejected with 409
    dup_res = client.post(
        "/api/admin/categories",
        headers=headers,
        json={"name": cat_name, "slug": f"diff-slug-{suffix}"},
    )
    assert dup_res.status_code == 409

    dup_slug_res = client.post(
        "/api/admin/categories",
        headers=headers,
        json={"name": f"Diff Name {suffix}", "slug": cat_slug},
    )
    assert dup_slug_res.status_code == 409

    # 4. Public categories API must immediately reflect the new category
    pub_res = client.get("/api/categories")
    assert pub_res.status_code == 200
    pub_cats = pub_res.json()
    matched = [c for c in pub_cats if c["id"] == cat_id]
    assert len(matched) == 1
    assert matched[0]["name"] == cat_name
    assert matched[0]["slug"] == cat_slug

    # 5. Admin updates the category
    updated_name = f"Luxury Outdoor {suffix}"
    patch_res = client.patch(
        f"/api/admin/categories/{cat_id}",
        headers=headers,
        json={"name": updated_name},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == updated_name

    # Public API must immediately reflect the update
    pub_res2 = client.get("/api/categories")
    matched2 = [c for c in pub_res2.json() if c["id"] == cat_id]
    assert len(matched2) == 1
    assert matched2[0]["name"] == updated_name

    # 6. Admin deletes the category
    del_res = client.delete(f"/api/admin/categories/{cat_id}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["deleted_id"] == cat_id

    # Public API must immediately reflect deletion
    pub_res3 = client.get("/api/categories")
    matched3 = [c for c in pub_res3.json() if c["id"] == cat_id]
    assert len(matched3) == 0


def test_admin_category_delete_blocked_when_products_exist(admin_auth_fixture):
    """Verify that deleting a category with associated products is blocked with HTTP 400."""
    headers = admin_auth_fixture["headers"]
    db = admin_auth_fixture["db"]
    admin = admin_auth_fixture["admin"]
    suffix = uuid.uuid4().hex[:6]

    # Create category
    cat = models.Category(name=f"Has Products {suffix}", slug=f"has-products-{suffix}")
    db.add(cat)
    db.commit()
    db.refresh(cat)
    admin_auth_fixture["created_cat_ids"].append(cat.id)

    # Attach product to this category
    product = models.Product(
        seller_id=admin.id,
        category_id=cat.id,
        name=f"Product in {cat.name}",
        price=49.99,
        stock_quantity=5,
        is_active=True,
    )
    db.add(product)
    db.commit()

    # Attempt to delete category
    del_res = client.delete(f"/api/admin/categories/{cat.id}", headers=headers)
    assert del_res.status_code == 400
    assert "contains products" in del_res.json()["detail"].lower()

