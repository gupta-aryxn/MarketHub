"""
Regression test suite verifying resolution of the Cart item synchronization HTTP 409 error.

Tests cover:
1. Adding products with active variants without variant_id (Quick Add / Wishlist / Reorder flows) -> No 409, auto-resolves to default active variant.
2. Adding products with explicit variant_id -> Preserves specific variant selection.
3. Adding standard products without variants -> Correctly adds with variant_id=None.
4. Duplicate add requests -> Aggregates quantity atomically without duplicate rows.
5. Cart item quantity updates -> Correctly updates quantity without 409 conflicts.
6. Guest cart synchronization (/api/cart/sync) -> Merges items with and without variant_id smoothly.
7. Wishlist move to cart (/api/wishlist/move-to-cart) -> Moves product with variants smoothly without 409.
8. Genuine error conditions (nonexistent product, out-of-stock quantity) -> Appropriately returns proper status codes without hiding errors.
"""

import os
import sys
import uuid
from decimal import Decimal

import pytest

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


@pytest.fixture(scope="module")
def cart_test_env():
    """Set up database fixtures: category, seller, products (with and without variants), buyer user."""
    db = SessionLocal()
    try:
        # Category
        cat = models.Category(
            name=f"Cart Test Cat {uuid.uuid4().hex[:6]}",
            slug=f"cart-cat-{uuid.uuid4().hex[:6]}",
            description="Category for cart tests",
        )
        db.add(cat)
        db.commit()
        db.refresh(cat)

        # Seller User & Application
        seller = models.User(
            name="Cart Test Seller",
            email=f"seller_{uuid.uuid4().hex[:6]}@carttest.com",
            hashed_password=hash_password("Pass@123"),
            role="SELLER",
        )
        db.add(seller)
        db.commit()
        db.refresh(seller)

        app_record = models.SellerApplication(
            user_id=seller.id,
            shop_name=f"Cart Boutique {uuid.uuid4().hex[:4]}",
            business_type="INDIVIDUAL",
            status="APPROVED",
        )
        db.add(app_record)
        db.commit()

        # Product 1: Standard product without variants
        prod_standard = models.Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="Standard Coffee Mug",
            description="Ceramic mug",
            price=Decimal("15.00"),
            stock_quantity=50,
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod_standard)
        db.commit()
        db.refresh(prod_standard)

        # Product 2: Product WITH variants
        prod_variants = models.Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="Artisan Wool Scarf",
            description="Handwoven woolen scarf",
            price=Decimal("45.00"),
            stock_quantity=30,
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod_variants)
        db.commit()
        db.refresh(prod_variants)

        # Variants for Product 2:
        # Variant A: In stock (stock=20)
        var_a = models.ProductVariant(
            product_id=prod_variants.id,
            sku=f"SCARF-RED-{uuid.uuid4().hex[:4]}",
            title="Crimson Red / Medium",
            price=Decimal("45.00"),
            stock_quantity=20,
            is_active=True,
            attributes={"color": "Red", "size": "M"},
        )
        # Variant B: In stock (stock=10)
        var_b = models.ProductVariant(
            product_id=prod_variants.id,
            sku=f"SCARF-BLU-{uuid.uuid4().hex[:4]}",
            title="Navy Blue / Large",
            price=Decimal("50.00"),
            stock_quantity=10,
            is_active=True,
            attributes={"color": "Blue", "size": "L"},
        )
        # Variant C: Inactive variant
        var_c = models.ProductVariant(
            product_id=prod_variants.id,
            sku=f"SCARF-GRN-{uuid.uuid4().hex[:4]}",
            title="Forest Green / Small",
            price=Decimal("40.00"),
            stock_quantity=5,
            is_active=False,
            attributes={"color": "Green", "size": "S"},
        )
        db.add_all([var_a, var_b, var_c])
        db.commit()
        db.refresh(var_a)
        db.refresh(var_b)
        db.refresh(var_c)

        # Buyer User
        buyer = models.User(
            name="Cart Test Buyer",
            email=f"buyer_{uuid.uuid4().hex[:6]}@carttest.com",
            hashed_password=hash_password("Pass@123"),
            role="BUYER",
        )
        db.add(buyer)
        db.commit()
        db.refresh(buyer)

        buyer_token = create_access_token(buyer.id)

        yield {
            "seller": seller,
            "buyer": buyer,
            "token": buyer_token,
            "prod_standard": prod_standard,
            "prod_variants": prod_variants,
            "var_a": var_a,
            "var_b": var_b,
            "var_c": var_c,
        }
    finally:
        try:
            p_ids = [prod_standard.id, prod_variants.id]
            db.query(models.WishlistItem).filter(models.WishlistItem.product_id.in_(p_ids)).delete(synchronize_session=False)
            db.query(models.CartItem).filter(models.CartItem.product_id.in_(p_ids)).delete(synchronize_session=False)
            db.query(models.Cart).filter(models.Cart.user_id == buyer.id).delete(synchronize_session=False)
            db.query(models.ProductVariant).filter(models.ProductVariant.product_id.in_(p_ids)).delete(synchronize_session=False)
            db.query(models.Product).filter(models.Product.id.in_(p_ids)).delete(synchronize_session=False)
            db.query(models.SellerApplication).filter(models.SellerApplication.user_id == seller.id).delete(synchronize_session=False)
            db.query(models.User).filter(models.User.id.in_([seller.id, buyer.id])).delete(synchronize_session=False)
            db.query(models.Category).filter(models.Category.id == cat.id).delete(synchronize_session=False)
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()


def test_add_variant_product_without_variant_id_succeeds(cart_test_env):
    """
    Test 1: Adding a product with active variants without specifying variant_id
    (simulating Quick Add from catalog, Wishlist, or Reorder) must succeed with 200,
    NOT return HTTP 409 Conflict.
    """
    token = cart_test_env["token"]
    prod_variants = cart_test_env["prod_variants"]
    var_a = cart_test_env["var_a"]

    # Clear cart first
    client.delete("/api/cart", headers={"Authorization": f"Bearer {token}"})

    # Add product without variant_id
    res = client.post(
        "/api/cart/items",
        json={"product_id": prod_variants.id, "quantity": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, f"Expected 200 OK, got {res.status_code}: {res.text}"
    cart = res.json()
    assert len(cart["items"]) == 1
    item = cart["items"][0]
    assert item["product_id"] == prod_variants.id
    # Auto-resolved to the first active in-stock variant (var_a)
    assert item["variant_id"] == var_a.id
    assert item["variant_title"] == var_a.title
    assert item["price"] == float(var_a.price)
    assert item["quantity"] == 1


def test_add_variant_product_with_explicit_variant_id(cart_test_env):
    """
    Test 2: Adding a product with explicit variant_id must preserve the chosen variant.
    """
    token = cart_test_env["token"]
    prod_variants = cart_test_env["prod_variants"]
    var_b = cart_test_env["var_b"]

    res = client.post(
        "/api/cart/items",
        json={"product_id": prod_variants.id, "variant_id": var_b.id, "quantity": 2},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    cart = res.json()
    # Now cart has var_a and var_b
    assert len(cart["items"]) == 2
    item_b = next(i for i in cart["items"] if i["variant_id"] == var_b.id)
    assert item_b["quantity"] == 2
    assert item_b["variant_title"] == var_b.title


def test_add_standard_product_without_variants(cart_test_env):
    """
    Test 3: Standard products without variants work as expected with variant_id=None.
    """
    token = cart_test_env["token"]
    prod_standard = cart_test_env["prod_standard"]

    res = client.post(
        "/api/cart/items",
        json={"product_id": prod_standard.id, "quantity": 3},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    cart = res.json()
    item_std = next(i for i in cart["items"] if i["product_id"] == prod_standard.id)
    assert item_std["variant_id"] is None
    assert item_std["quantity"] == 3


def test_duplicate_add_aggregates_quantity(cart_test_env):
    """
    Test 4: Adding the same product/variant again increments quantity without creating duplicate rows.
    """
    token = cart_test_env["token"]
    prod_variants = cart_test_env["prod_variants"]
    var_a = cart_test_env["var_a"]

    # var_a was previously added with qty 1; add 2 more without variant_id (auto-resolves to var_a)
    res = client.post(
        "/api/cart/items",
        json={"product_id": prod_variants.id, "quantity": 2},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200
    cart = res.json()
    items_a = [i for i in cart["items"] if i["variant_id"] == var_a.id]
    assert len(items_a) == 1, "Duplicate items found for the same variant!"
    assert items_a[0]["quantity"] == 3  # 1 + 2


def test_update_cart_item_quantity(cart_test_env):
    """
    Test 5: Updating cart item quantity via PATCH /api/cart/items/{id} updates cleanly.
    """
    token = cart_test_env["token"]
    cart_res = client.get("/api/cart", headers={"Authorization": f"Bearer {token}"})
    cart = cart_res.json()
    item = cart["items"][0]

    # Update quantity to 4
    patch_res = client.patch(
        f"/api/cart/items/{item['id']}",
        json={"quantity": 4},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert patch_res.status_code == 200
    updated_item = next(i for i in patch_res.json()["items"] if i["id"] == item["id"])
    assert updated_item["quantity"] == 4


def test_guest_cart_sync_with_variants(cart_test_env):
    """
    Test 6: POST /api/cart/sync handles guest items with and without variant_id
    without dropping items or raising 409.
    """
    token = cart_test_env["token"]
    prod_standard = cart_test_env["prod_standard"]
    prod_variants = cart_test_env["prod_variants"]
    var_b = cart_test_env["var_b"]

    # Clear cart
    client.delete("/api/cart", headers={"Authorization": f"Bearer {token}"})

    sync_payload = {
        "items": [
            {"product_id": prod_standard.id, "quantity": 1},
            {"product_id": prod_variants.id, "quantity": 2},  # variant_id omitted
            {"product_id": prod_variants.id, "variant_id": var_b.id, "quantity": 1},  # explicit variant_id
        ]
    }

    res = client.post("/api/cart/sync", json=sync_payload, headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    cart = res.json()
    assert len(cart["items"]) == 3
    # Verify standard item
    assert any(i["product_id"] == prod_standard.id and i["variant_id"] is None for i in cart["items"])
    # Verify auto-resolved variant item
    assert any(i["product_id"] == prod_variants.id and i["variant_id"] == cart_test_env["var_a"].id for i in cart["items"])
    # Verify explicit variant item
    assert any(i["product_id"] == prod_variants.id and i["variant_id"] == var_b.id for i in cart["items"])


def test_wishlist_move_to_cart_with_variants(cart_test_env):
    """
    Test 7: POST /api/wishlist/move-to-cart moves a product with variants into cart
    without throwing HTTP 409.
    """
    token = cart_test_env["token"]
    prod_variants = cart_test_env["prod_variants"]

    # Add to wishlist first
    client.post(
        "/api/wishlist/items",
        json={"product_id": prod_variants.id},
        headers={"Authorization": f"Bearer {token}"},
    )

    # Move to cart
    res = client.post(
        "/api/wishlist/move-to-cart",
        json={"product_id": prod_variants.id},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 200, f"Expected 200, got {res.status_code}: {res.text}"
    cart = res.json()
    assert any(i["product_id"] == prod_variants.id for i in cart["items"])


def test_genuine_400_and_404_errors_preserved(cart_test_env):
    """
    Test 8: Ensure legitimate business validations are preserved (not masked or suppressed).
    - Requesting quantity > stock returns 400 Bad Request
    - Nonexistent product returns 404 Not Found
    """
    token = cart_test_env["token"]
    prod_standard = cart_test_env["prod_standard"]

    # Excess stock request (stock is 50, request 9999)
    res_excess = client.post(
        "/api/cart/items",
        json={"product_id": prod_standard.id, "quantity": 9999},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res_excess.status_code == 400
    assert "exceeds available stock" in res_excess.json()["detail"].lower()

    # Nonexistent product
    res_404 = client.post(
        "/api/cart/items",
        json={"product_id": 99999999, "quantity": 1},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res_404.status_code == 404
