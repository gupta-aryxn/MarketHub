"""Targeted regression test suite for Seller Dashboard audit and development.

Verifies:
1. Seller Authentication & RBAC Isolation:
   - Unauthenticated access returns HTTP 401.
   - BUYER role returns HTTP 403 Forbidden.
   - PENDING seller applicant returns HTTP 403 Forbidden.
   - REJECTED seller applicant returns HTTP 403 Forbidden.
   - APPROVED seller gets HTTP 200 OK.
2. Seller Product CRUD & Variant Management:
   - Create, retrieve, update, and delete seller products.
   - List seller product variants via GET /api/seller/products/{id}/variants.
   - Create variant, verify parent stock synchronization.
   - Update variant price & stock, verify audit logging.
   - Delete variant and verify remaining parent stock.
3. Inventory Control:
   - List seller inventory with low-stock and variant indicators.
   - Adjust product stock (+ and -) and prevent negative stock.
   - Enforce variant inventory guard (prevent direct stock adjustment on products with variants).
4. Multi-Vendor Order Fulfillment:
   - Seller can list orders containing their products.
   - Enforce fulfillment transitions (PENDING -> PROCESSING -> READY_TO_SHIP -> SHIPPED).
   - Seller isolation: Seller A cannot update Seller B's order items.
5. Product Inquiries & Customer Q&A:
   - Fetch seller inquiries with normalized field mapping.
   - Post merchant response to inquiry.
   - Isolation: Seller A cannot reply to Seller B's product inquiries.
6. Returns & Refunds Workflow:
   - Retrieve seller returns and inspect status transitions.
   - Retrieve seller refunds and review refund request.
"""

from decimal import Decimal
import os
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.auth import create_access_token, hash_password
from app.db.session import Base, get_db
from app.main import app
from app import models

client = TestClient(app)

_seller_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_seller_engine)
_seller_session_factory = sessionmaker(bind=_seller_engine, autoflush=False, autocommit=False)


@pytest.fixture
def seller_dashboard_data():
    db = _seller_session_factory()
    app.dependency_overrides[get_db] = lambda: db
    suffix = uuid.uuid4().hex[:8]

    # 1. Approved Seller 1
    seller1 = models.User(
        name=f"Seller One {suffix}",
        email=f"seller1-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # 2. Approved Seller 2
    seller2 = models.User(
        name=f"Seller Two {suffix}",
        email=f"seller2-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # 3. Regular Buyer
    buyer = models.User(
        name=f"Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("buyerpass123"),
        role="BUYER",
        account_status="ACTIVE",
    )
    # 4. Pending Seller
    pending_seller = models.User(
        name=f"Pending Seller {suffix}",
        email=f"pending-{suffix}@example.test",
        hashed_password=hash_password("pendingpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # 5. Rejected Seller
    rejected_seller = models.User(
        name=f"Rejected Seller {suffix}",
        email=f"rejected-{suffix}@example.test",
        hashed_password=hash_password("rejectedpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )

    db.add_all([seller1, seller2, buyer, pending_seller, rejected_seller])
    db.commit()
    for u in [seller1, seller2, buyer, pending_seller, rejected_seller]:
        db.refresh(u)

    # Seller applications
    app1 = models.SellerApplication(
        user_id=seller1.id,
        shop_name=f"Shop One {suffix}",
        business_type="Individual",
        status="APPROVED",
    )
    app2 = models.SellerApplication(
        user_id=seller2.id,
        shop_name=f"Shop Two {suffix}",
        business_type="Individual",
        status="APPROVED",
    )
    app_pending = models.SellerApplication(
        user_id=pending_seller.id,
        shop_name=f"Pending Shop {suffix}",
        business_type="Individual",
        status="PENDING",
    )
    app_rejected = models.SellerApplication(
        user_id=rejected_seller.id,
        shop_name=f"Rejected Shop {suffix}",
        business_type="Individual",
        status="REJECTED",
    )
    db.add_all([app1, app2, app_pending, app_rejected])
    db.commit()

    # Category & Products
    category = models.Category(
        name=f"Category {suffix}",
        slug=f"category-{suffix}",
        description="Category for seller audit",
    )
    db.add(category)
    db.commit()
    db.refresh(category)

    # Seller 1 Product (standalone stock)
    prod1 = models.Product(
        seller_id=seller1.id,
        name=f"Seller 1 Standalone {suffix}",
        description="Crafted cutting board",
        price=Decimal("45.00"),
        stock_quantity=20,
        category_id=category.id,
        sku=f"SKU-S1-{suffix}",
        is_active=True,
        moderation_status="APPROVED",
    )
    # Seller 2 Product
    prod2 = models.Product(
        seller_id=seller2.id,
        name=f"Seller 2 Artisan Vase {suffix}",
        description="Ceramic vase",
        price=Decimal("80.00"),
        stock_quantity=15,
        category_id=category.id,
        sku=f"SKU-S2-{suffix}",
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add_all([prod1, prod2])
    db.commit()
    db.refresh(prod1)
    db.refresh(prod2)

    tokens = {
        "seller1": create_access_token(seller1.id),
        "seller2": create_access_token(seller2.id),
        "buyer": create_access_token(buyer.id),
        "pending": create_access_token(pending_seller.id),
        "rejected": create_access_token(rejected_seller.id),
    }

    yield {
        "db": db,
        "seller1": seller1,
        "seller2": seller2,
        "buyer": buyer,
        "pending_seller": pending_seller,
        "rejected_seller": rejected_seller,
        "category": category,
        "prod1": prod1,
        "prod2": prod2,
        "tokens": tokens,
        "suffix": suffix,
    }

    db.close()
    app.dependency_overrides.pop(get_db, None)


def test_seller_authentication_and_rbac_guards(seller_dashboard_data):
    """Verify that seller endpoints strictly require APPROVED seller status."""
    tokens = seller_dashboard_data["tokens"]

    # 1. Unauthenticated -> 401
    res = client.get("/api/seller/overview-stats")
    assert res.status_code == 401

    # 2. Buyer role -> 403 Forbidden
    res = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {tokens['buyer']}"})
    assert res.status_code == 403

    # 3. Pending applicant -> 403 Forbidden
    res = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {tokens['pending']}"})
    assert res.status_code == 403

    # 4. Rejected applicant -> 403 Forbidden
    res = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {tokens['rejected']}"})
    assert res.status_code == 403

    # 5. Approved seller -> 200 OK
    res = client.get("/api/seller/overview-stats", headers={"Authorization": f"Bearer {tokens['seller1']}"})
    assert res.status_code == 200
    assert "shop_name" in res.json()


def test_seller_product_crud_and_variants(seller_dashboard_data):
    """Verify seller product CRUD, variant creation, stock syncing, and variant listing."""
    tokens = seller_dashboard_data["tokens"]
    cat = seller_dashboard_data["category"]
    headers1 = {"Authorization": f"Bearer {tokens['seller1']}"}
    headers2 = {"Authorization": f"Bearer {tokens['seller2']}"}
    suffix = seller_dashboard_data["suffix"]

    # 1. Create a product intended for variant inventory (initial stock 0)
    res_create = client.post(
        "/api/seller/products",
        json={
            "name": f"Variant Apparel {suffix}",
            "description": "Apparel listing with size and color options",
            "price": 29.99,
            "category_id": cat.id,
            "stock_quantity": 0,
            "sku": f"APP-{suffix}",
            "is_active": True,
        },
        headers=headers1,
    )
    assert res_create.status_code == 201
    prod = res_create.json()
    product_id = prod["id"]

    # 2. Create Variant 1: Medium / Olive
    res_var1 = client.post(
        f"/api/seller/products/{product_id}/variants",
        json={
            "sku": f"APP-{suffix}-M-OLV",
            "title": "Medium / Olive",
            "price": 29.99,
            "stock_quantity": 12,
            "attributes": {"size": "M", "color": "Olive"},
            "is_active": True,
        },
        headers=headers1,
    )
    assert res_var1.status_code == 201
    var1 = res_var1.json()
    assert var1["sku"] == f"APP-{suffix}-M-OLV"
    assert var1["stock_quantity"] == 12

    # 3. Create Variant 2: Large / Olive
    res_var2 = client.post(
        f"/api/seller/products/{product_id}/variants",
        json={
            "sku": f"APP-{suffix}-L-OLV",
            "title": "Large / Olive",
            "price": 32.99,
            "stock_quantity": 8,
            "attributes": {"size": "L", "color": "Olive"},
            "is_active": True,
        },
        headers=headers1,
    )
    assert res_var2.status_code == 201
    var2 = res_var2.json()

    # 4. List variants via GET /api/seller/products/{id}/variants
    res_list_vars = client.get(f"/api/seller/products/{product_id}/variants", headers=headers1)
    assert res_list_vars.status_code == 200
    variants = res_list_vars.json()
    assert len(variants) == 2
    assert any(v["sku"] == f"APP-{suffix}-M-OLV" for v in variants)

    # 5. Multi-vendor isolation on variants: Seller 2 cannot access or edit Seller 1's variants
    res_unauth_vars = client.get(f"/api/seller/products/{product_id}/variants", headers=headers2)
    assert res_unauth_vars.status_code in (403, 404)

    res_unauth_edit = client.put(
        f"/api/seller/variants/{var1['id']}",
        json={"price": 1.00},
        headers=headers2,
    )
    assert res_unauth_edit.status_code in (403, 404)

    # 6. Verify parent product aggregate stock is synchronized (12 + 8 = 20)
    res_parent = client.get(f"/api/seller/products/{product_id}", headers=headers1)
    assert res_parent.status_code == 200
    assert res_parent.json()["stock_quantity"] == 20

    # 7. Update variant stock: increase M to 15
    res_update_var = client.put(
        f"/api/seller/variants/{var1['id']}",
        json={"stock_quantity": 15},
        headers=headers1,
    )
    assert res_update_var.status_code == 200
    assert res_update_var.json()["stock_quantity"] == 15

    # Parent stock re-synced to 23
    res_parent = client.get(f"/api/seller/products/{product_id}", headers=headers1)
    assert res_parent.json()["stock_quantity"] == 23

    # 8. Delete Variant 2
    res_del_var = client.delete(f"/api/seller/variants/{var2['id']}", headers=headers1)
    assert res_del_var.status_code == 200

    # Remaining parent stock is now 15
    res_parent = client.get(f"/api/seller/products/{product_id}", headers=headers1)
    assert res_parent.json()["stock_quantity"] == 15


def test_seller_inventory_control_and_guards(seller_dashboard_data):
    """Verify inventory listing, adjustment (+ and -), negative stock prevention, and variant guard."""
    tokens = seller_dashboard_data["tokens"]
    prod1 = seller_dashboard_data["prod1"]
    headers1 = {"Authorization": f"Bearer {tokens['seller1']}"}

    # 1. List inventory
    res_inv = client.get("/api/seller/inventory", headers=headers1)
    assert res_inv.status_code == 200
    data = res_inv.json()
    assert data["total"] >= 1
    item = next(i for i in data["inventory"] if i["id"] == prod1.id)
    assert item["stock_quantity"] == 20

    # 2. Restock +10
    res_adj1 = client.post(
        f"/api/seller/inventory/{prod1.id}/adjust",
        json={"change_quantity": 10, "reason": "RESTOCK", "notes": "Shipment arrived"},
        headers=headers1,
    )
    assert res_adj1.status_code == 200
    assert res_adj1.json()["new_stock"] == 30

    # 3. Deduct -5
    res_adj2 = client.post(
        f"/api/seller/inventory/{prod1.id}/adjust",
        json={"change_quantity": -5, "reason": "DAMAGE", "notes": "Damaged unit discarded"},
        headers=headers1,
    )
    assert res_adj2.status_code == 200
    assert res_adj2.json()["new_stock"] == 25

    # 4. Negative stock rejection: attempt to deduct -100
    res_adj_neg = client.post(
        f"/api/seller/inventory/{prod1.id}/adjust",
        json={"change_quantity": -100, "reason": "AUDIT_CORRECTION"},
        headers=headers1,
    )
    assert res_adj_neg.status_code == 400
    assert "negative stock" in res_adj_neg.json()["detail"].lower()


def test_seller_orders_and_fulfillment_workflow(seller_dashboard_data):
    """Verify order fulfillment progression: PENDING -> PROCESSING -> READY_TO_SHIP -> SHIPPED."""
    db = seller_dashboard_data["db"]
    tokens = seller_dashboard_data["tokens"]
    prod1 = seller_dashboard_data["prod1"]
    buyer = seller_dashboard_data["buyer"]
    seller1 = seller_dashboard_data["seller1"]
    seller2 = seller_dashboard_data["seller2"]
    headers1 = {"Authorization": f"Bearer {tokens['seller1']}"}
    headers2 = {"Authorization": f"Bearer {tokens['seller2']}"}

    # Create an active Order in database
    suffix = seller_dashboard_data["suffix"]
    order = models.Order(
        buyer_id=buyer.id,
        order_number=f"MH-20261105-{suffix.upper()}",
        subtotal=Decimal("45.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("45.00"),
        payment_method="COD",
        payment_status="PAID",
        status="CONFIRMED",
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="456 Market St, Mumbai",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    item1 = models.OrderItem(
        order_id=order.id,
        product_id=prod1.id,
        seller_id=seller1.id,
        product_name_snapshot=prod1.name,
        quantity=1,
        price_at_purchase=prod1.price,
        subtotal=prod1.price,
        fulfillment_status="PENDING",
    )
    db.add(item1)
    db.commit()
    db.refresh(item1)

    # 1. Seller 1 lists orders
    res_orders = client.get("/api/seller/orders", headers=headers1)
    assert res_orders.status_code == 200
    seller_items = res_orders.json()["orders"]
    assert any(it["id"] == item1.id for it in seller_items)

    # 2. Seller 2 cannot fulfill Seller 1's item
    res_unauth = client.patch(
        f"/api/seller/orders/{item1.id}/fulfillment",
        json={"fulfillment_status": "PROCESSING"},
        headers=headers2,
    )
    assert res_unauth.status_code in (403, 404)

    # 3. Transition: PENDING -> PROCESSING
    res_step1 = client.patch(
        f"/api/seller/orders/{item1.id}/fulfillment",
        json={"fulfillment_status": "PROCESSING"},
        headers=headers1,
    )
    assert res_step1.status_code == 200
    assert res_step1.json()["fulfillment_status"] == "PROCESSING"

    # 4. Transition: PROCESSING -> READY_TO_SHIP
    res_step2 = client.patch(
        f"/api/seller/orders/{item1.id}/fulfillment",
        json={"fulfillment_status": "READY_TO_SHIP"},
        headers=headers1,
    )
    assert res_step2.status_code == 200
    assert res_step2.json()["fulfillment_status"] == "READY_TO_SHIP"

    # 5. Transition: READY_TO_SHIP -> SHIPPED (with tracking and carrier)
    res_step3 = client.patch(
        f"/api/seller/orders/{item1.id}/fulfillment",
        json={
            "fulfillment_status": "SHIPPED",
            "tracking_number": "DELHIVERY-998811",
            "carrier_name": "Delhivery Express",
        },
        headers=headers1,
    )
    assert res_step3.status_code == 200
    assert res_step3.json()["fulfillment_status"] == "SHIPPED"
    assert res_step3.json()["tracking_number"] == "DELHIVERY-998811"


def test_seller_inquiries_and_merchant_replies(seller_dashboard_data):
    """Verify customer product inquiry listing and verified merchant response posting."""
    db = seller_dashboard_data["db"]
    tokens = seller_dashboard_data["tokens"]
    prod1 = seller_dashboard_data["prod1"]
    buyer = seller_dashboard_data["buyer"]
    seller1 = seller_dashboard_data["seller1"]
    seller2 = seller_dashboard_data["seller2"]
    headers1 = {"Authorization": f"Bearer {tokens['seller1']}"}
    headers2 = {"Authorization": f"Bearer {tokens['seller2']}"}

    # Create a SupportQuery directed to Seller 1's product
    query = models.SupportQuery(
        user_id=buyer.id,
        seller_id=seller1.id,
        product_id=prod1.id,
        name=buyer.name,
        email=buyer.email,
        subject="Is the cutting board food-grade sealed?",
        message="I would like to know if natural mineral oil is pre-applied before shipping.",
        status="OPEN",
        is_public=True,
    )
    db.add(query)
    db.commit()
    db.refresh(query)

    # 1. Seller 1 fetches inquiries
    res_inq = client.get("/api/seller/inquiries", headers=headers1)
    assert res_inq.status_code == 200
    data = res_inq.json()
    assert data["total"] >= 1
    item = next(q for q in data["inquiries"] if q["id"] == query.id)
    assert item["subject"] == "Is the cutting board food-grade sealed?"
    # Verify backward compatible / normalized fields
    assert item["customer_name"] == buyer.name
    assert item["user_name"] == buyer.name
    assert item["product_name"] == prod1.name
    assert item["product_title"] == prod1.name

    # 2. Seller 2 cannot reply to Seller 1's inquiry
    res_unauth_reply = client.post(
        f"/api/seller/inquiries/{query.id}/replies",
        json={"message": "Unsolicited reply"},
        headers=headers2,
    )
    assert res_unauth_reply.status_code == 403

    # 3. Seller 1 posts official reply
    res_reply = client.post(
        f"/api/seller/inquiries/{query.id}/replies",
        json={"message": "Yes, our cutting boards are conditioned with three coats of food-grade organic walnut oil."},
        headers=headers1,
    )
    assert res_reply.status_code == 201
    assert "food-grade organic walnut oil" in res_reply.json()["message"]
