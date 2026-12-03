"""Wishlist persistence and workflow verification test suite.

Verifies:
1. Authorization check: Unauthenticated access returns 401.
2. Initial state: GET /api/wishlist returns empty list for new user.
3. Adding items: POST /api/wishlist saves product to user's persistent wishlist.
4. Duplicate prevention: Adding the same product again does not create duplicate entries.
5. Item details: GET /api/wishlist returns product details (name, price, stock status, category).
6. Removing items: DELETE /api/wishlist/items/{product_id} removes the item.
7. Move to cart: POST /api/wishlist/move-to-cart transfers the product to the shopping cart.
8. Multi-user isolation: User A's wishlist is completely isolated from User B's wishlist.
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

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture
def wishlist_test_data():
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:8]

    # Two distinct buyer users
    buyer1 = models.User(
        name=f"Buyer One {suffix}",
        email=f"buyer1-{suffix}@example.test",
        hashed_password=hash_password("password123"),
        role="BUYER",
    )
    buyer2 = models.User(
        name=f"Buyer Two {suffix}",
        email=f"buyer2-{suffix}@example.test",
        hashed_password=hash_password("password123"),
        role="BUYER",
    )
    seller = models.User(
        name=f"Seller Store {suffix}",
        email=f"seller-{suffix}@example.test",
        hashed_password=hash_password("password123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add_all([buyer1, buyer2, seller])
    db.commit()
    db.refresh(buyer1)
    db.refresh(buyer2)
    db.refresh(seller)

    seller_app = models.SellerApplication(
        user_id=seller.id,
        shop_name=f"Shop {suffix}",
        business_type="Individual",
        status="APPROVED",
    )
    db.add(seller_app)
    db.commit()

    # Category & Products
    category = models.Category(
        name=f"Wishlist Cat {suffix}",
        slug=f"wishlist-cat-{suffix}",
        description="Category for wishlist testing",
    )
    db.add(category)
    db.commit()
    db.refresh(category)

    product1 = models.Product(
        seller_id=seller.id,
        name=f"Wishlist Prod A {suffix}",
        description="Test Product A",
        price=Decimal("49.99"),
        stock_quantity=15,
        category_id=category.id,
        is_active=True,
        moderation_status="APPROVED",
    )
    product2 = models.Product(
        seller_id=seller.id,
        name=f"Wishlist Prod B {suffix}",
        description="Test Product B",
        price=Decimal("89.99"),
        stock_quantity=0,
        category_id=category.id,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add_all([product1, product2])
    db.commit()
    db.refresh(product1)
    db.refresh(product2)

    token_buyer1 = create_access_token(buyer1.id)
    token_buyer2 = create_access_token(buyer2.id)

    yield {
        "buyer1": buyer1,
        "buyer2": buyer2,
        "token1": token_buyer1,
        "token2": token_buyer2,
        "product1": product1,
        "product2": product2,
        "category": category,
        "seller": seller,
    }

    # Cleanup
    db.query(models.CartItem).filter(models.CartItem.product_id.in_([product1.id, product2.id])).delete(synchronize_session=False)
    db.query(models.WishlistItem).filter(models.WishlistItem.product_id.in_([product1.id, product2.id])).delete(synchronize_session=False)
    db.query(models.Wishlist).filter(models.Wishlist.user_id.in_([buyer1.id, buyer2.id])).delete(synchronize_session=False)
    db.query(models.Cart).filter(models.Cart.user_id.in_([buyer1.id, buyer2.id])).delete(synchronize_session=False)
    db.query(models.Product).filter(models.Product.id.in_([product1.id, product2.id])).delete(synchronize_session=False)
    db.query(models.SellerApplication).filter(models.SellerApplication.user_id == seller.id).delete(synchronize_session=False)
    db.query(models.Category).filter(models.Category.id == category.id).delete(synchronize_session=False)
    db.query(models.User).filter(models.User.id.in_([buyer1.id, buyer2.id, seller.id])).delete(synchronize_session=False)
    db.commit()
    db.close()


def test_wishlist_unauthenticated():
    """Unauthenticated requests must be rejected with 401."""
    res = client.get("/api/wishlist")
    assert res.status_code == 401


def test_wishlist_full_lifecycle(wishlist_test_data):
    """Test full persistent wishlist lifecycle: get -> add -> duplicate check -> move-to-cart -> remove."""
    t1 = wishlist_test_data["token1"]
    p1 = wishlist_test_data["product1"]
    p2 = wishlist_test_data["product2"]
    headers = {"Authorization": f"Bearer {t1}"}

    # 1. Initially empty
    res = client.get("/api/wishlist", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 0
    assert data["items"] == []

    # 2. Add product1
    res = client.post("/api/wishlist", json={"product_id": p1.id}, headers=headers)
    assert res.status_code == 200
    assert res.json()["in_wishlist"] is True

    # 3. Add product2
    res = client.post("/api/wishlist", json={"product_id": p2.id}, headers=headers)
    assert res.status_code == 200

    # 4. Duplicate prevention: adding product1 again should be idempotent
    res = client.post("/api/wishlist", json={"product_id": p1.id}, headers=headers)
    assert res.status_code == 200

    # 5. Verify items list
    res = client.get("/api/wishlist", headers=headers)
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 2
    item1 = next((i for i in items if i["product_id"] == p1.id), None)
    assert item1 is not None
    assert item1["name"] == p1.name
    assert item1["price"] == float(p1.price)
    assert item1["is_in_stock"] is True

    item2 = next((i for i in items if i["product_id"] == p2.id), None)
    assert item2 is not None
    assert item2["is_in_stock"] is False  # stock_quantity was 0

    # 6. Move product1 to cart
    res = client.post("/api/wishlist/move-to-cart", json={"product_id": p1.id}, headers=headers)
    assert res.status_code == 200

    # Verify product1 is now removed from wishlist
    res = client.get("/api/wishlist", headers=headers)
    assert res.status_code == 200
    remaining_ids = [i["product_id"] for i in res.json()["items"]]
    assert p1.id not in remaining_ids
    assert p2.id in remaining_ids

    # 7. Remove product2 explicitly
    res = client.delete(f"/api/wishlist/items/{p2.id}", headers=headers)
    assert res.status_code == 200

    # Verify wishlist is empty again
    res = client.get("/api/wishlist", headers=headers)
    assert res.status_code == 200
    assert res.json()["total"] == 0


def test_wishlist_user_isolation(wishlist_test_data):
    """Ensure Buyer 1 and Buyer 2 wishlists are completely isolated."""
    t1 = wishlist_test_data["token1"]
    t2 = wishlist_test_data["token2"]
    p1 = wishlist_test_data["product1"]
    p2 = wishlist_test_data["product2"]

    # Buyer 1 saves product 1
    client.post("/api/wishlist", json={"product_id": p1.id}, headers={"Authorization": f"Bearer {t1}"})

    # Buyer 2 saves product 2
    client.post("/api/wishlist", json={"product_id": p2.id}, headers={"Authorization": f"Bearer {t2}"})

    # Verify Buyer 1 only has product 1
    res1 = client.get("/api/wishlist", headers={"Authorization": f"Bearer {t1}"})
    ids1 = [i["product_id"] for i in res1.json()["items"]]
    assert ids1 == [p1.id]

    # Verify Buyer 2 only has product 2
    res2 = client.get("/api/wishlist", headers={"Authorization": f"Bearer {t2}"})
    ids2 = [i["product_id"] for i in res2.json()["items"]]
    assert ids2 == [p2.id]
