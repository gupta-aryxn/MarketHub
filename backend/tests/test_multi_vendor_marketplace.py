"""
Comprehensive Multi-Vendor Marketplace Integration Test Suite for MarketHub.

Covers:
1. Seller Product Ownership & Strict Isolation (Seller A cannot edit/delete Seller B's products)
2. Delivery Address Management CRUD & Default Flag Management
3. Persistent Cart & Guest Sync on Authentication
4. Multi-Seller Checkout Summary, Authoritative Calculation & COD Eligibility
5. Atomic Multi-Vendor Order Placement & Inventory Deduction with Row-Locking
6. Overselling Protection (Atomic Validation)
7. Seller Fulfillment Isolation & Status Transitions
8. Order Cancellation & Automatic Stock Restocking
9. Public Storefront Boutique Profile & Merchant Customization
"""

import os
import sys
import uuid
import pytest
from datetime import datetime

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal
from app import models
from app.core.auth import hash_password, create_access_token

client = TestClient(app)


@pytest.fixture(scope="module")
def marketplace_env():
    db = SessionLocal()
    try:
        # 1. Category
        cat = db.query(models.Category).filter(models.Category.name == "Artisan Crafts").first()
        if not cat:
            cat = models.Category(
                name=f"Artisan Crafts {uuid.uuid4().hex[:4]}",
                slug=f"artisan-{uuid.uuid4().hex[:6]}",
                description="Handmade artisan goods",
            )
            db.add(cat)
            db.commit()
            db.refresh(cat)

        # 2. Seller 1 (Atelier Woodworks)
        seller1 = models.User(
            name="Marcus Vance",
            email=f"marcus_{uuid.uuid4().hex[:6]}@atelier.com",
            hashed_password=hash_password("Pass@123"),
            role="SELLER",
        )
        db.add(seller1)
        db.commit()
        db.refresh(seller1)

        seller1_app = models.SellerApplication(
            user_id=seller1.id,
            shop_name="Atelier Woodworks",
            business_description="Handcrafted timber and fine homewares.",
            status="APPROVED",
            city="Jaipur",
            state="Rajasthan",
            business_type="INDIVIDUAL",
        )
        db.add(seller1_app)

        # 3. Seller 2 (Solaris Ceramics)
        seller2 = models.User(
            name="Elena Rostova",
            email=f"elena_{uuid.uuid4().hex[:6]}@solaris.com",
            hashed_password=hash_password("Pass@123"),
            role="SELLER",
        )
        db.add(seller2)
        db.commit()
        db.refresh(seller2)

        seller2_app = models.SellerApplication(
            user_id=seller2.id,
            shop_name="Solaris Ceramics",
            business_description="Contemporary stoneware and ceramic tableware.",
            status="APPROVED",
            city="Udaipur",
            state="Rajasthan",
            business_type="INDIVIDUAL",
        )
        db.add(seller2_app)

        # 4. Buyer
        buyer = models.User(
            name="Aarav Sharma",
            email=f"aarav_{uuid.uuid4().hex[:6]}@patron.com",
            hashed_password=hash_password("Pass@123"),
            role="BUYER",
        )
        db.add(buyer)
        db.commit()
        db.refresh(buyer)

        # 5. Products
        # Seller 1 Product (COD eligible)
        prod1 = models.Product(
            seller_id=seller1.id,
            category_id=cat.id,
            name="Walnut Cutting Board",
            description="Solid organic black walnut block.",
            price=75.00,
            stock_quantity=10,
            is_active=True,
            sku=f"SKU-WCB-{uuid.uuid4().hex[:6].upper()}",
            is_cod_eligible=True,
            is_returnable=True,
            return_window_days=14,
        )
        db.add(prod1)

        # Seller 2 Product (Prepaid only, no COD)
        prod2 = models.Product(
            seller_id=seller2.id,
            category_id=cat.id,
            name="Minimalist Ceramic Vase",
            description="Hand-thrown matte ceramic vase.",
            price=120.00,
            stock_quantity=5,
            is_active=True,
            sku=f"SKU-MCV-{uuid.uuid4().hex[:6].upper()}",
            is_cod_eligible=False,
            is_returnable=True,
            return_window_days=7,
        )
        db.add(prod2)

        db.commit()
        db.refresh(prod1)
        db.refresh(prod2)

        tokens = {
            "seller1": create_access_token(seller1.id),
            "seller2": create_access_token(seller2.id),
            "buyer": create_access_token(buyer.id),
        }

        yield {
            "category": cat,
            "seller1": seller1,
            "seller2": seller2,
            "buyer": buyer,
            "prod1": prod1,
            "prod2": prod2,
            "tokens": tokens,
        }
    finally:
        db.close()


def test_seller_product_ownership_enforcement(marketplace_env):
    """
    Test 1: Seller A product creation automatically assigns Seller A id.
    Seller B cannot update or delete Seller A's product (403 Forbidden).
    """
    tokens = marketplace_env["tokens"]
    seller1 = marketplace_env["seller1"]
    prod1 = marketplace_env["prod1"]

    # Seller 2 attempts to edit Seller 1's product
    res_edit = client.patch(
        f"/api/seller/products/{prod1.id}",
        json={"name": "Hacked Title", "price": 1.00},
        headers={"Authorization": f"Bearer {tokens['seller2']}"},
    )
    assert res_edit.status_code in [403, 404], "Seller 2 must be forbidden from editing Seller 1's product"

    # Seller 2 attempts to delete Seller 1's product
    res_del = client.delete(
        f"/api/seller/products/{prod1.id}",
        headers={"Authorization": f"Bearer {tokens['seller2']}"},
    )
    assert res_del.status_code in [403, 404], "Seller 2 must be forbidden from deleting Seller 1's product"

    # Seller 1 views their products list -> prod1 is present
    res_list = client.get(
        "/api/seller/products",
        headers={"Authorization": f"Bearer {tokens['seller1']}"},
    )
    assert res_list.status_code == 200
    seller1_product_ids = [p["id"] for p in res_list.json()["products"]]
    assert prod1.id in seller1_product_ids

    # Seller 2 views their products list -> prod1 is NOT present
    res_list2 = client.get(
        "/api/seller/products",
        headers={"Authorization": f"Bearer {tokens['seller2']}"},
    )
    assert res_list2.status_code == 200
    seller2_product_ids = [p["id"] for p in res_list2.json()["products"]]
    assert prod1.id not in seller2_product_ids


def test_address_management_crud(marketplace_env):
    """
    Test 2: Address management CRUD for buyer.
    """
    token = marketplace_env["tokens"]["buyer"]

    # 1. Create Address 1 (Default)
    addr1_payload = {
        "full_name": "Aarav Sharma",
        "phone": "9876543210",
        "street_address": "42 Heritage Boulevard",
        "apartment": "Suite 3B",
        "city": "Jaipur",
        "state": "Rajasthan",
        "pincode": "302001",
        "country": "India",
        "is_default": True,
        "address_type": "HOME",
    }
    res_create1 = client.post("/api/addresses", json=addr1_payload, headers={"Authorization": f"Bearer {token}"})
    assert res_create1.status_code in [200, 201]
    addr1 = res_create1.json()
    assert addr1["is_default"] is True
    assert addr1["city"] == "Jaipur"

    # 2. Create Address 2 (Non-default)
    addr2_payload = {
        "full_name": "Aarav Sharma Office",
        "phone": "9876543211",
        "street_address": "88 Tech Park Way",
        "city": "Jaipur",
        "state": "Rajasthan",
        "pincode": "302002",
        "is_default": False,
        "address_type": "WORK",
    }
    res_create2 = client.post("/api/addresses", json=addr2_payload, headers={"Authorization": f"Bearer {token}"})
    assert res_create2.status_code in [200, 201]
    addr2 = res_create2.json()
    assert addr2["is_default"] is False

    # 3. Set Address 2 as Default -> Address 1 should no longer be default
    res_def = client.patch(f"/api/addresses/{addr2['id']}/default", headers={"Authorization": f"Bearer {token}"})
    assert res_def.status_code == 200
    assert res_def.json()["is_default"] is True

    # 4. List addresses -> verify 2 addresses and default status
    res_list = client.get("/api/addresses", headers={"Authorization": f"Bearer {token}"})
    assert res_list.status_code == 200
    addresses = res_list.json()
    assert len(addresses) >= 2
    matched_addr1 = next(a for a in addresses if a["id"] == addr1["id"])
    matched_addr2 = next(a for a in addresses if a["id"] == addr2["id"])
    assert matched_addr2["is_default"] is True
    assert matched_addr1["is_default"] is False

    # 5. Update Address 1
    res_up = client.put(
        f"/api/addresses/{addr1['id']}",
        json={"apartment": "Penthouse A"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res_up.status_code == 200
    assert res_up.json()["apartment"] == "Penthouse A"

    # Set back addr1 as default for checkout tests
    client.patch(f"/api/addresses/{addr1['id']}/default", headers={"Authorization": f"Bearer {token}"})


def test_persistent_cart_and_guest_sync(marketplace_env):
    """
    Test 3: Persistent backend cart and guest item sync on login.
    """
    token = marketplace_env["tokens"]["buyer"]
    prod1 = marketplace_env["prod1"]
    prod2 = marketplace_env["prod2"]

    # 1. Clear cart
    client.delete("/api/cart", headers={"Authorization": f"Bearer {token}"})

    # 2. Add item to cart
    res_add = client.post(
        "/api/cart/items",
        json={"product_id": prod1.id, "quantity": 2},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res_add.status_code == 200
    cart = res_add.json()
    assert len(cart["items"]) == 1
    assert cart["items"][0]["quantity"] == 2
    assert cart["subtotal"] == 150.0

    cart_item_id = cart["items"][0]["id"]

    # 3. Update quantity
    res_patch = client.patch(
        f"/api/cart/items/{cart_item_id}",
        json={"quantity": 3},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["items"][0]["quantity"] == 3

    # 4. Sync guest items on login (adds prod2 and increments prod1 by 1)
    sync_payload = {
        "items": [
            {"product_id": prod1.id, "quantity": 1},
            {"product_id": prod2.id, "quantity": 1},
        ]
    }
    res_sync = client.post("/api/cart/sync", json=sync_payload, headers={"Authorization": f"Bearer {token}"})
    assert res_sync.status_code == 200
    synced_cart = res_sync.json()
    assert len(synced_cart["items"]) == 2

    # Prod1 qty was 3, sync added 1 -> total 4
    item1 = next(i for i in synced_cart["items"] if i["product_id"] == prod1.id)
    assert item1["quantity"] == 4

    # Prod2 was new -> qty 1
    item2 = next(i for i in synced_cart["items"] if i["product_id"] == prod2.id)
    assert item2["quantity"] == 1


def test_multi_seller_checkout_summary_and_cod(marketplace_env):
    """
    Test 4: Checkout summary calculates multi-seller groups and authoritative COD eligibility.
    Since prod2 is NOT COD eligible, overall cod_eligible_all must be False.
    """
    token = marketplace_env["tokens"]["buyer"]

    res_sum = client.post(
        "/api/checkout/summary",
        json={"shipping_pincode": "302001"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res_sum.status_code == 200
    summary = res_sum.json()

    # Must contain 2 distinct seller groups
    assert len(summary["groups"]) == 2
    seller_ids = {g["seller_id"] for g in summary["groups"]}
    assert marketplace_env["seller1"].id in seller_ids
    assert marketplace_env["seller2"].id in seller_ids

    # COD must be False because prod2 is not COD eligible
    assert summary["cod_eligible_all"] is False

    # Authoritative total calculation
    expected_subtotal = (75.0 * 4) + (120.0 * 1) # 300 + 120 = 420.0
    assert summary["subtotal"] == expected_subtotal
    assert summary["total"] >= expected_subtotal


def test_atomic_multi_vendor_order_placement_and_inventory(marketplace_env):
    """
    Test 5: Create multi-vendor order.
    - Creates 1 parent Order with unique MH-YYYYMMDD-XXXX order number.
    - Creates 2 OrderItem records linked to respective sellers.
    - Deducts inventory atomically with row-locking.
    - Clears user cart upon checkout.
    """
    token = marketplace_env["tokens"]["buyer"]
    prod1 = marketplace_env["prod1"]
    prod2 = marketplace_env["prod2"]

    initial_stock_prod1 = prod1.stock_quantity
    initial_stock_prod2 = prod2.stock_quantity

    # Place Order with PREPAID_PENDING (since COD is false for prod2)
    order_payload = {
        "payment_method": "PREPAID_PENDING",
    }
    res_order = client.post("/api/orders", json=order_payload, headers={"Authorization": f"Bearer {token}"})
    assert res_order.status_code in [200, 201], f"Order placement failed: {res_order.text}"
    order = res_order.json()

    # Verify unique order number format: MH-YYYYMMDD-XXXX
    assert order["order_number"].startswith("MH-")
    assert len(order["order_number"]) >= 15

    # Verify items
    assert len(order["items"]) == 2
    item1 = next(it for it in order["items"] if it["product_id"] == prod1.id)
    item2 = next(it for it in order["items"] if it["product_id"] == prod2.id)

    assert item1["quantity"] == 4
    assert item1["seller_id"] == marketplace_env["seller1"].id
    assert item1["fulfillment_status"] == "PROCESSING"

    assert item2["quantity"] == 1
    assert item2["seller_id"] == marketplace_env["seller2"].id
    assert item2["fulfillment_status"] == "PROCESSING"

    # Verify inventory was atomically deducted from database
    db = SessionLocal()
    try:
        updated_p1 = db.query(models.Product).filter(models.Product.id == prod1.id).first()
        updated_p2 = db.query(models.Product).filter(models.Product.id == prod2.id).first()

        assert updated_p1.stock_quantity == initial_stock_prod1 - 4
        assert updated_p2.stock_quantity == initial_stock_prod2 - 1

        # Verify inventory adjustments recorded
        adj1 = db.query(models.InventoryAdjustment).filter(
            models.InventoryAdjustment.product_id == prod1.id,
            models.InventoryAdjustment.change_quantity == -4
        ).first()
        assert adj1 is not None
        assert adj1.reason == "ORDER_PURCHASE"
    finally:
        db.close()

    # Verify cart was cleared
    res_cart = client.get("/api/cart", headers={"Authorization": f"Bearer {token}"})
    assert res_cart.status_code == 200
    assert len(res_cart.json()["items"]) == 0


def test_overselling_protection(marketplace_env):
    """
    Test 6: Creating an order exceeding remaining stock is rejected.
    """
    token = marketplace_env["tokens"]["buyer"]
    prod2 = marketplace_env["prod2"]

    db = SessionLocal()
    current_stock = db.query(models.Product).filter(models.Product.id == prod2.id).first().stock_quantity
    db.close()

    # Attempt Direct Buy with quantity > current_stock
    excessive_qty = current_stock + 10
    direct_order_payload = {
        "payment_method": "PREPAID_PENDING",
        "direct_buy_item": {
            "product_id": prod2.id,
            "quantity": excessive_qty,
        }
    }
    res_fail = client.post("/api/orders", json=direct_order_payload, headers={"Authorization": f"Bearer {token}"})
    assert res_fail.status_code == 400
    assert "Insufficient" in res_fail.json()["detail"]


def test_seller_fulfillment_isolation_and_transitions(marketplace_env):
    """
    Test 7: Fulfillment isolation between sellers.
    Seller 1 can only view and update Seller 1's items.
    """
    seller1_token = marketplace_env["tokens"]["seller1"]
    seller2_token = marketplace_env["seller2"]
    seller2_jwt = marketplace_env["tokens"]["seller2"]
    buyer_token = marketplace_env["tokens"]["buyer"]

    # 1. Seller 1 views their orders
    res_s1_orders = client.get("/api/seller/orders", headers={"Authorization": f"Bearer {seller1_token}"})
    assert res_s1_orders.status_code == 200
    s1_items = res_s1_orders.json()["orders"]
    assert len(s1_items) >= 1
    s1_item = s1_items[0]
    assert s1_item["product_id"] == marketplace_env["prod1"].id

    # 2. Seller 2 attempts to update Seller 1's order item -> 404 or 403
    res_unauth_update = client.patch(
        f"/api/seller/orders/{s1_item['id']}/fulfillment",
        json={"fulfillment_status": "SHIPPED", "tracking_number": "TRK-FAKE-001"},
        headers={"Authorization": f"Bearer {seller2_jwt}"},
    )
    assert res_unauth_update.status_code in [403, 404]

    # Mark order payment as PAID so that merchant fulfillment can proceed
    db = SessionLocal()
    target_order = db.query(models.Order).filter(models.Order.id == s1_item["order_id"]).first()
    target_order.payment_status = "PAID"
    db.commit()
    db.close()

    # 3. Seller 1 updates their item: PROCESSING -> READY_TO_SHIP
    res_up1 = client.patch(
        f"/api/seller/orders/{s1_item['id']}/fulfillment",
        json={"fulfillment_status": "READY_TO_SHIP"},
        headers={"Authorization": f"Bearer {seller1_token}"},
    )
    assert res_up1.status_code == 200
    assert res_up1.json()["fulfillment_status"] == "READY_TO_SHIP"

    # 4. Seller 1 updates item: READY_TO_SHIP -> SHIPPED with tracking number
    res_up2 = client.patch(
        f"/api/seller/orders/{s1_item['id']}/fulfillment",
        json={
            "fulfillment_status": "SHIPPED",
            "tracking_number": "BLUE-DART-992817",
            "carrier_name": "Blue Dart Express"
        },
        headers={"Authorization": f"Bearer {seller1_token}"},
    )
    assert res_up2.status_code == 200
    assert res_up2.json()["fulfillment_status"] == "SHIPPED"
    assert res_up2.json()["tracking_number"] == "BLUE-DART-992817"

    # 5. Buyer views My Orders -> sees updated status and tracking number
    res_buyer_orders = client.get("/api/orders", headers={"Authorization": f"Bearer {buyer_token}"})
    assert res_buyer_orders.status_code == 200
    buyer_orders = res_buyer_orders.json()["orders"]
    matched_order = next(o for o in buyer_orders if o["id"] == s1_item["order_id"])
    matched_item = next(it for it in matched_order["items"] if it["id"] == s1_item["id"])
    assert matched_item["fulfillment_status"] == "SHIPPED"
    assert matched_item["tracking_number"] == "BLUE-DART-992817"


def test_order_cancellation_and_automatic_restocking(marketplace_env):
    """
    Test 8: Buyer cancels an order before dispatch -> inventory is automatically restocked.
    """
    buyer_token = marketplace_env["tokens"]["buyer"]
    prod1 = marketplace_env["prod1"]

    db = SessionLocal()
    stock_before = db.query(models.Product).filter(models.Product.id == prod1.id).first().stock_quantity
    db.close()

    # 1. Place a single direct order
    res_new_order = client.post(
        "/api/orders",
        json={
            "payment_method": "PREPAID_PENDING",
            "direct_buy_item": {"product_id": prod1.id, "quantity": 2},
        },
        headers={"Authorization": f"Bearer {buyer_token}"},
    )
    assert res_new_order.status_code in [200, 201]
    new_order = res_new_order.json()
    order_id = new_order["id"]

    # Verify stock reduced by 2
    db = SessionLocal()
    stock_after_order = db.query(models.Product).filter(models.Product.id == prod1.id).first().stock_quantity
    assert stock_after_order == stock_before - 2
    db.close()

    # 2. Buyer cancels order
    res_cancel = client.post(
        f"/api/orders/{order_id}/cancel",
        json={"reason": "Customer changed mind"},
        headers={"Authorization": f"Bearer {buyer_token}"},
    )
    assert res_cancel.status_code == 200
    cancelled_order = res_cancel.json()
    assert cancelled_order["status"] == "CANCELLED"
    assert cancelled_order["items"][0]["fulfillment_status"] == "CANCELLED"

    # 3. Verify stock is restored
    db = SessionLocal()
    stock_restored = db.query(models.Product).filter(models.Product.id == prod1.id).first().stock_quantity
    assert stock_restored == stock_before, "Stock must be fully restored upon order cancellation"

    # Verify inventory adjustment log
    adj = db.query(models.InventoryAdjustment).filter(
        models.InventoryAdjustment.product_id == prod1.id,
        models.InventoryAdjustment.change_quantity == 2
    ).first()
    assert adj is not None
    assert adj.reason == "ORDER_CANCELLED"
    db.close()


def test_public_store_profile_and_customization(marketplace_env):
    """
    Test 9: Public Boutique Store Profile & Seller Branding updates.
    """
    seller1 = marketplace_env["seller1"]
    seller1_token = marketplace_env["tokens"]["seller1"]

    # 1. Update branding via PATCH /api/seller/store
    branding_payload = {
        "shop_name": "Atelier Woodworks & Studio",
        "logo_url": "https://images.unsplash.com/photo-1544716278-ca5e3f4abd8c",
        "banner_url": "https://images.unsplash.com/photo-1513694203232-719a280e022f",
        "business_description": "Custom heritage joinery and sustainable timber craftsmanship.",
    }
    res_update = client.patch(
        "/api/seller/store",
        json=branding_payload,
        headers={"Authorization": f"Bearer {seller1_token}"},
    )
    assert res_update.status_code == 200

    # 2. Retrieve public store profile
    res_public = client.get(f"/api/stores/{seller1.id}")
    assert res_public.status_code == 200
    store_profile = res_public.json()

    assert store_profile["shop_name"] == "Atelier Woodworks & Studio"
    assert store_profile["logo_url"] == branding_payload["logo_url"]
    assert store_profile["banner_url"] == branding_payload["banner_url"]
    assert store_profile["is_verified"] is True
    assert len(store_profile["products"]) >= 1
    assert store_profile["products"][0]["name"] == "Walnut Cutting Board"


def test_rejected_seller_product_protection_and_guards(marketplace_env):
    """
    Test 10: Rejection of seller deactivates products and prevents management/storefront access.
    """
    db = SessionLocal()
    admin_user = db.query(models.User).filter(models.User.role == "ADMIN").first()
    if not admin_user:
        admin_user = models.User(
            name="Marketplace Test Admin",
            email=f"admin_{uuid.uuid4().hex[:6]}@test.com",
            hashed_password=hash_password("Pass@123"),
            role="ADMIN",
        )
        db.add(admin_user)
        db.commit()
        db.refresh(admin_user)
    admin_token = create_access_token(admin_user.id)
    
    # 1. Create a candidate seller with pending application and 1 active product
    suffix = uuid.uuid4().hex[:6]
    candidate = models.User(
        name=f"Candidate {suffix}",
        email=f"candidate_{suffix}@test.com",
        hashed_password=hash_password("Pass@123"),
        role="SELLER",
    )
    db.add(candidate)
    db.commit()
    db.refresh(candidate)

    candidate_app = models.SellerApplication(
        user_id=candidate.id,
        shop_name=f"Candidate Shop {suffix}",
        business_address="123 Test St",
        phone="9998887770",
        status="PENDING",
        business_type="INDIVIDUAL",
    )
    db.add(candidate_app)
    db.commit()
    db.refresh(candidate_app)

    candidate_prod = models.Product(
        seller_id=candidate.id,
        category_id=marketplace_env["category"].id,
        name=f"Candidate Sample Item {suffix}",
        description="Sample product under review",
        price=49.99,
        stock_quantity=10,
        sku=f"SKU-CAND-{suffix.upper()}",
        is_active=True,
    )
    db.add(candidate_prod)
    db.commit()
    db.refresh(candidate_prod)

    candidate_id = candidate.id
    candidate_app_id = candidate_app.id
    candidate_prod_id = candidate_prod.id
    db.close()

    candidate_token = create_access_token(candidate.id)
    candidate_token = create_access_token(candidate_id)

    # 2. Before approval, candidate cannot manage products (403 Forbidden)
    res_add = client.post(
        "/api/seller/products",
        json={
            "name": "Unauthorized Item",
            "category_id": marketplace_env["category"].id,
            "price": 20.0,
            "stock_quantity": 5,
        },
        headers={"Authorization": f"Bearer {candidate_token}"},
    )
    assert res_add.status_code == 403

    # 3. Storefront /api/stores/{id} returns 404 for non-approved merchant
    res_store_pre = client.get(f"/api/stores/{candidate_id}")
    assert res_store_pre.status_code == 404

    # 4. Admin rejects candidate seller application
    res_reject = client.patch(
        f"/api/admin/seller-applications/{candidate_app_id}",
        json={"status": "REJECTED", "rejection_reason": "Incomplete business documentation provided."},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert res_reject.status_code == 200

    # 5. Verify all active products owned by this seller are deactivated (is_active = False)
    db = SessionLocal()
    updated_prod = db.query(models.Product).filter(models.Product.id == candidate_prod_id).first()
    assert updated_prod.is_active is False, "Products owned by rejected sellers must be deactivated"
    db.close()

    # 6. Rejected seller cannot reactivate product (403 Forbidden)
    res_reactivate = client.patch(
        f"/api/seller/products/{candidate_prod_id}",
        json={"is_active": True},
        headers={"Authorization": f"Bearer {candidate_token}"},
    )
    assert res_reactivate.status_code == 403

    # 7. Public store endpoint returns 404 for rejected seller
    res_store_post = client.get(f"/api/stores/{candidate_id}")
    assert res_store_post.status_code == 404
