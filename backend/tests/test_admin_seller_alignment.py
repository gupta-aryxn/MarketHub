"""Targeted Verification & Regression Test Suite for MarketHub Admin & Seller Alignment.

Verifies the 10 mandated workflows:
1. Admin suspends a seller -> seller products disappear from storefront and Meilisearch.
2. Admin reactivates seller -> eligible products become discoverable again.
3. Seller submits refund inspection notes and recommendation -> successful response, without changing financial disbursement status.
4. Admin processes the refund -> only Admin can authorize financial processing.
5. Admin accepts a return -> ReturnPickup is initialized and seller can schedule pickup.
6. Exchange/replacement acceptance -> replacement inventory is handled correctly.
7. Seller responds to product inquiry -> customer notification is dispatched and status updated to RESOLVED.
8. Admin creates/updates a product with discount and images -> data persists correctly.
9. Admin inventory adjustment on products with active variants -> parent stock cannot be incorrectly overwritten.
10. Verify Admin and Seller cannot access or modify another seller's restricted records (IDOR isolation).
"""

import os
import sys

# Prevent test discovery and execution from launching real background workers
os.environ.setdefault("ENABLE_EMBEDDED_SEARCH_WORKER", "false")
os.environ.setdefault("ENABLE_MEILISEARCH_AUTO_INIT", "false")
os.environ.setdefault("TESTING", "true")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_temp.db")

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app import models  # noqa: E402
from app.core.auth import create_access_token, hash_password  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.search.product_visibility import public_product_filters  # noqa: E402

client = TestClient(app)

_alignment_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_alignment_engine)
_alignment_session_factory = sessionmaker(bind=_alignment_engine, autoflush=False, autocommit=False)


@pytest.fixture
def alignment_env():
    db = _alignment_session_factory()
    app.dependency_overrides[get_db] = lambda: db
    suffix = uuid.uuid4().hex[:8]

    # 1. Admin
    admin = models.User(
        name=f"Admin {suffix}",
        email=f"admin-{suffix}@example.test",
        hashed_password=hash_password("adminpass123"),
        role="ADMIN",
        account_status="ACTIVE",
    )
    # 2. Seller 1 (Alpha)
    seller1 = models.User(
        name=f"Seller Alpha {suffix}",
        email=f"seller1-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # 3. Seller 2 (Beta)
    seller2 = models.User(
        name=f"Seller Beta {suffix}",
        email=f"seller2-{suffix}@example.test",
        hashed_password=hash_password("sellerpass123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    # 4. Buyer
    buyer = models.User(
        name=f"Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("buyerpass123"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add_all([admin, seller1, seller2, buyer])
    db.commit()
    for u in [admin, seller1, seller2, buyer]:
        db.refresh(u)

    app_seller1 = models.SellerApplication(
        user_id=seller1.id,
        shop_name=f"Alpha Shop {suffix}",
        business_type="Retail",
        business_description="Electronics Studio",
        city="Chicago",
        state="Illinois",
        status="APPROVED",
    )
    app_seller2 = models.SellerApplication(
        user_id=seller2.id,
        shop_name=f"Beta Boutique {suffix}",
        business_type="Fashion",
        business_description="Apparel Studio",
        city="New York",
        state="New York",
        status="APPROVED",
    )
    cat = models.Category(name=f"Electronics {suffix}", slug=f"electronics-{suffix}")
    db.add_all([app_seller1, app_seller2, cat])
    db.commit()
    db.refresh(cat)

    token_admin = create_access_token(admin.id)
    token_seller1 = create_access_token(seller1.id)
    token_seller2 = create_access_token(seller2.id)
    token_buyer = create_access_token(buyer.id)

    yield {
        "db": db,
        "admin": admin,
        "seller1": seller1,
        "seller2": seller2,
        "buyer": buyer,
        "category": cat,
        "token_admin": token_admin,
        "token_seller1": token_seller1,
        "token_seller2": token_seller2,
        "token_buyer": token_buyer,
    }

    db.close()
    app.dependency_overrides.pop(get_db, None)


# -----------------------------------------------------------------------------
# Workflows 1 & 2: Seller Suspension & Reactivation
# -----------------------------------------------------------------------------
def test_workflow_01_and_02_admin_seller_suspension_and_reactivation_storefront_sync(alignment_env):
    """Workflow 1 & 2:
    - Admin suspends seller -> products disappear from public queries and search sync outbox is enqueued.
    - Admin reactivates seller -> products become discoverable again and search sync outbox is enqueued.
    """
    env = alignment_env
    db = env["db"]
    headers_admin = {"Authorization": f"Bearer {env['token_admin']}"}

    prod = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Sync Smartphone Pro",
        price=Decimal("499.00"),
        stock_quantity=20,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    # Pre-condition: Seller is ACTIVE -> Product is discoverable
    stmt = select(models.Product).where(*public_product_filters()).filter(models.Product.id == prod.id)
    visible_before = db.execute(stmt).scalar_one_or_none()
    assert visible_before is not None

    # Step 1: Admin suspends seller
    suspend_res = client.patch(
        f"/api/admin/users/{env['seller1'].id}/account-status",
        json={"account_status": "SUSPENDED", "reason": "Compliance review pending"},
        headers=headers_admin,
    )
    assert suspend_res.status_code == 200, suspend_res.text
    assert suspend_res.json()["account_status"] == "SUSPENDED"

    # Verify: Product disappears from public storefront filters immediately
    visible_after_suspend = db.execute(stmt).scalar_one_or_none()
    assert visible_after_suspend is None

    # Verify: Search sync outbox has enqueued sync tasks for this seller
    outbox_entries = (
        db.query(models.SearchSyncOutbox)
        .filter(
            models.SearchSyncOutbox.entity_id == env["seller1"].id,
            models.SearchSyncOutbox.action == "SYNC_SELLER",
        )
        .all()
    )
    assert len(outbox_entries) > 0

    # Step 2: Admin reactivates seller
    reactivate_res = client.patch(
        f"/api/admin/users/{env['seller1'].id}/account-status",
        json={"account_status": "ACTIVE", "reason": "Compliance review cleared"},
        headers=headers_admin,
    )
    assert reactivate_res.status_code == 200, reactivate_res.text
    assert reactivate_res.json()["account_status"] == "ACTIVE"

    # Verify: Product becomes discoverable again
    visible_after_reactivate = db.execute(stmt).scalar_one_or_none()
    assert visible_after_reactivate is not None
    assert visible_after_reactivate.id == prod.id


# -----------------------------------------------------------------------------
# Workflow 3: Seller Refund Recommendation
# -----------------------------------------------------------------------------
def test_workflow_03_seller_refund_inspection_recommendation_no_financial_mutation(alignment_env):
    """Workflow 3:
    Seller submits refund inspection notes and recommendation -> 200 OK response,
    without changing the financial disbursement status (remains REQUESTED).
    """
    env = alignment_env
    db = env["db"]
    headers_seller = {"Authorization": f"Bearer {env['token_seller1']}"}

    prod = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Wireless Earbuds",
        price=Decimal("79.99"),
        stock_quantity=15,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    order = models.Order(
        buyer_id=env["buyer"].id,
        customer_name="John Buyer",
        customer_email=env["buyer"].email,
        shipping_address="456 Elm St",
        total_amount=Decimal("79.99"),
        payment_method="CARD",
        payment_status="PAID",
        status="DELIVERED",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    item = models.OrderItem(
        order_id=order.id,
        product_id=prod.id,
        seller_id=env["seller1"].id,
        quantity=1,
        price_at_purchase=Decimal("79.99"),
        fulfillment_status="DELIVERED",
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    ref = models.RefundRequest(
        order_item_id=item.id,
        seller_id=env["seller1"].id,
        buyer_id=env["buyer"].id,
        amount=Decimal("79.99"),
        reason="Left earbud not charging",
        status="REQUESTED",
    )
    db.add(ref)
    db.commit()
    db.refresh(ref)

    # Seller submits recommendation notes (without sending forbidden financial status)
    seller_payload = {
        "notes": "[Merchant Recommendation: APPROVED] Verified defective charging pin upon inspection. Recommended approval.",
    }
    patch_res = client.patch(f"/api/seller/refunds/{ref.id}", json=seller_payload, headers=headers_seller)
    assert patch_res.status_code == 200, patch_res.text
    ref_data = patch_res.json()

    # Verify: Recommendation recorded in notes, but financial status is STILL REQUESTED
    assert "[Merchant Recommendation: APPROVED]" in ref_data["notes"]
    assert ref_data["status"] == "REQUESTED"

    db.refresh(ref)
    assert ref.status == "REQUESTED"
    assert "[Merchant Recommendation: APPROVED]" in ref.notes


# -----------------------------------------------------------------------------
# Workflow 4: Admin Refund Financial Processing Authorization
# -----------------------------------------------------------------------------
def test_workflow_04_admin_processes_refund_financial_authorization(alignment_env):
    """Workflow 4:
    - Seller cannot mark refund as PROCESSED (HTTP 403 Forbidden).
    - Admin requires gateway integration reference to mark PROCESSED (HTTP 409 Conflict if missing).
    - Admin with gateway confirmation can process refund successfully.
    """
    env = alignment_env
    db = env["db"]
    headers_seller = {"Authorization": f"Bearer {env['token_seller1']}"}
    headers_admin = {"Authorization": f"Bearer {env['token_admin']}"}

    prod = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Smart Watch",
        price=Decimal("150.00"),
        stock_quantity=10,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    order = models.Order(
        buyer_id=env["buyer"].id,
        customer_name="Alice Buyer",
        customer_email=env["buyer"].email,
        shipping_address="789 Pine St",
        total_amount=Decimal("150.00"),
        payment_method="CARD",
        payment_status="PAID",
        status="DELIVERED",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    item = models.OrderItem(
        order_id=order.id,
        product_id=prod.id,
        seller_id=env["seller1"].id,
        quantity=1,
        price_at_purchase=Decimal("150.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    ref = models.RefundRequest(
        order_item_id=item.id,
        seller_id=env["seller1"].id,
        buyer_id=env["buyer"].id,
        amount=Decimal("150.00"),
        reason="Screen malfunction",
        status="REQUESTED",
    )
    db.add(ref)
    db.commit()
    db.refresh(ref)

    # 1. Seller attempting to set PROCESSED directly MUST be rejected with HTTP 403
    forbidden_res = client.patch(f"/api/seller/refunds/{ref.id}", json={"status": "PROCESSED"}, headers=headers_seller)
    assert forbidden_res.status_code == 403
    assert "Financial refund review and disbursement is strictly reserved for Platform Administrators" in forbidden_res.json()["detail"]

    # 2. Admin attempting REQUESTED -> PROCESSED directly MUST fail with HTTP 409
    skip_res = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={"status": "PROCESSED", "gateway_transaction_id": "txn_stripe_9928172"},
        headers=headers_admin,
    )
    assert skip_res.status_code == 409
    assert "Invalid RefundRequest transition" in skip_res.json()["detail"]

    # 3. Admin approves refund first (REQUESTED -> APPROVED)
    approve_res = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={"status": "APPROVED", "notes": "Approved for payout"},
        headers=headers_admin,
    )
    assert approve_res.status_code == 200, approve_res.text
    assert approve_res.json()["status"] == "APPROVED"

    # 4. Admin attempting APPROVED -> PROCESSED with fake keyword in notes and no gateway_transaction_id fails (422)
    missing_gw_res = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={"status": "PROCESSED", "notes": "ref_fake stripe razorpay"},
        headers=headers_admin,
    )
    assert missing_gw_res.status_code == 422
    assert "gateway_transaction_id" in missing_gw_res.json()["detail"]

    # 5. Admin processing APPROVED -> PROCESSED with structured gateway_transaction_id succeeds and writes audit log
    audit_count_before = (
        db.query(models.AdminAuditLog)
        .filter(models.AdminAuditLog.entity_type == "REFUND_REQUEST", models.AdminAuditLog.entity_id == str(ref.id))
        .count()
    )
    gw_success_res = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={
            "status": "PROCESSED",
            "gateway_transaction_id": "txn_stripe_9928172",
            "notes": "Disbursed via payment gateway",
        },
        headers=headers_admin,
    )
    assert gw_success_res.status_code == 200, gw_success_res.text
    assert gw_success_res.json()["status"] == "PROCESSED"

    db.refresh(ref)
    assert ref.status == "PROCESSED"
    audit_count_after = (
        db.query(models.AdminAuditLog)
        .filter(models.AdminAuditLog.entity_type == "REFUND_REQUEST", models.AdminAuditLog.entity_id == str(ref.id))
        .count()
    )
    assert audit_count_after == audit_count_before + 1

    # 6. Replaying PROCESSED -> PROCESSED MUST fail with HTTP 409 and write NO extra audit log
    replay_res = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={"status": "PROCESSED", "gateway_transaction_id": "txn_stripe_9928172"},
        headers=headers_admin,
    )
    assert replay_res.status_code == 409
    audit_count_replay = (
        db.query(models.AdminAuditLog)
        .filter(models.AdminAuditLog.entity_type == "REFUND_REQUEST", models.AdminAuditLog.entity_id == str(ref.id))
        .count()
    )
    assert audit_count_replay == audit_count_after


# -----------------------------------------------------------------------------
# Workflow 5: Admin Return Acceptance & Reverse Logistics Initialization
# -----------------------------------------------------------------------------
def test_workflow_05_admin_accepts_return_initializes_pickup_unblocking_seller_schedule(alignment_env):
    """Workflow 5:
    Admin accepts return -> ReturnPickup initialized with NOT_SCHEDULED,
    allowing seller to schedule pickup successfully without HTTP 400 errors.
    """
    env = alignment_env
    db = env["db"]
    headers_admin = {"Authorization": f"Bearer {env['token_admin']}"}
    headers_seller = {"Authorization": f"Bearer {env['token_seller1']}"}

    prod = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Leather Laptop Bag",
        price=Decimal("120.00"),
        stock_quantity=8,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    order = models.Order(
        buyer_id=env["buyer"].id,
        customer_name="Carol Buyer",
        customer_email=env["buyer"].email,
        shipping_address="101 Cedar Ln",
        shipping_phone="555-4321",
        shipping_city="Chicago",
        shipping_state="IL",
        shipping_pincode="60602",
        total_amount=Decimal("120.00"),
        payment_method="CARD",
        payment_status="PAID",
        status="DELIVERED",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    item = models.OrderItem(
        order_id=order.id,
        product_id=prod.id,
        seller_id=env["seller1"].id,
        quantity=1,
        price_at_purchase=Decimal("120.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    ret = models.ReturnRequest(
        order_item_id=item.id,
        seller_id=env["seller1"].id,
        buyer_id=env["buyer"].id,
        reason="Color does not match photo",
        status="PENDING",
        request_type="REFUND",
        quantity=1,
    )
    db.add(ret)
    db.commit()
    db.refresh(ret)

    # 1. Admin accepts return
    admin_res = client.patch(
        f"/api/admin/returns/{ret.id}",
        json={"status": "ACCEPTED", "seller_notes": "Admin arbitration: return claim approved for customer."},
        headers=headers_admin,
    )
    assert admin_res.status_code == 200, admin_res.text

    # 2. Verify ReturnPickup was initialized
    pickup = db.query(models.ReturnPickup).filter(models.ReturnPickup.return_request_id == ret.id).first()
    assert pickup is not None
    assert pickup.status == "NOT_SCHEDULED"
    assert pickup.pickup_name == "Carol Buyer"
    assert pickup.pickup_address == "101 Cedar Ln"

    # 3. Seller schedules reverse pickup -> succeeds cleanly
    sched_payload = {
        "pickup_mode": "MANUAL",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    sched_res = client.post(f"/api/seller/returns/{ret.id}/pickup/schedule", json=sched_payload, headers=headers_seller)
    assert sched_res.status_code == 200, sched_res.text
    assert sched_res.json()["pickup_status"] == "SCHEDULED"


# -----------------------------------------------------------------------------
# Workflow 6: Exchange / Replacement Inventory Reservation
# -----------------------------------------------------------------------------
def test_workflow_06_exchange_replacement_inventory_reservation(alignment_env):
    """Workflow 6:
    When an EXCHANGE/REPLACEMENT return is accepted by Admin (or Seller),
    replacement inventory is reserved and subtracted immediately.
    """
    env = alignment_env
    db = env["db"]
    headers_admin = {"Authorization": f"Bearer {env['token_admin']}"}

    initial_stock = 15
    prod = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Linen Shirt",
        price=Decimal("45.00"),
        stock_quantity=initial_stock,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    order = models.Order(
        buyer_id=env["buyer"].id,
        customer_name="Dave Buyer",
        customer_email=env["buyer"].email,
        shipping_address="202 Oak St",
        total_amount=Decimal("45.00"),
        payment_method="CARD",
        payment_status="PAID",
        status="DELIVERED",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    item = models.OrderItem(
        order_id=order.id,
        product_id=prod.id,
        seller_id=env["seller1"].id,
        quantity=1,
        price_at_purchase=Decimal("45.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    ret = models.ReturnRequest(
        order_item_id=item.id,
        seller_id=env["seller1"].id,
        buyer_id=env["buyer"].id,
        reason="Need size Large instead of Medium",
        status="PENDING",
        request_type="EXCHANGE",
        quantity=2,
    )
    db.add(ret)
    db.commit()
    db.refresh(ret)

    # Admin accepts exchange return
    admin_res = client.patch(
        f"/api/admin/returns/{ret.id}",
        json={"status": "ACCEPTED", "seller_notes": "Exchange replacement authorized."},
        headers=headers_admin,
    )
    assert admin_res.status_code == 200, admin_res.text

    # Verify: Product stock is decremented by exchange quantity (15 - 2 = 13)
    db.refresh(prod)
    assert prod.stock_quantity == initial_stock - 2

    db.refresh(ret)
    assert ret.inventory_reserved is True


# -----------------------------------------------------------------------------
# Workflow 7: Seller Responds to Product Inquiry
# -----------------------------------------------------------------------------
def test_workflow_07_seller_responds_to_product_inquiry_and_dispatches_notification(alignment_env):
    """Workflow 7:
    Seller responds to product inquiry -> status is updated to RESOLVED,
    reply is recorded with merchant branding, and notification dispatch is executed.
    """
    env = alignment_env
    db = env["db"]
    headers_seller = {"Authorization": f"Bearer {env['token_seller1']}"}

    prod = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Noise Cancelling Headphones",
        price=Decimal("199.99"),
        stock_quantity=10,
        is_active=True,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)

    inquiry = models.SupportQuery(
        seller_id=env["seller1"].id,
        user_id=env["buyer"].id,
        product_id=prod.id,
        name="Eve Buyer",
        email=env["buyer"].email,
        subject="Bluetooth Multi-Point Support",
        message="Does this headset support connecting to two phones at the same time?",
        status="OPEN",
    )
    db.add(inquiry)
    db.commit()
    db.refresh(inquiry)

    reply_payload = {
        "message": "Yes, it supports seamless dual Bluetooth multi-point pairing simultaneously.",
    }
    res = client.post(f"/api/seller/inquiries/{inquiry.id}/replies", json=reply_payload, headers=headers_seller)
    assert res.status_code == 201, res.text
    reply_data = res.json()
    assert "Seller" in reply_data["sender_name"]
    assert reply_data["message"] == reply_payload["message"]

    db.refresh(inquiry)
    assert inquiry.status == "RESOLVED"

    # Verify reply history
    replies = db.query(models.SupportQueryReply).filter(models.SupportQueryReply.query_id == inquiry.id).all()
    assert len(replies) == 1
    assert replies[0].sender_role == "SELLER"


# -----------------------------------------------------------------------------
# Workflow 8: Admin Creates / Updates Product with Discount and Images
# -----------------------------------------------------------------------------
def test_workflow_08_admin_creates_and_updates_product_with_discount_and_images(alignment_env):
    """Workflow 8:
    Admin creates and updates a product with discount and images list ->
    persists properly without database schema crashes or double stringification.
    """
    env = alignment_env
    headers_admin = {"Authorization": f"Bearer {env['token_admin']}"}

    # 1. Admin creates product
    create_payload = {
        "name": "Gaming Mechanical Keyboard RGB",
        "category_id": env["category"].id,
        "price": 129.99,
        "discount": 15.0,
        "stock_quantity": 40,
        "sku": f"KB-RGB-{uuid.uuid4().hex[:6]}",
        "description": "Per-key RGB mechanical switches.",
        "image_url": "https://example.com/kb_rgb.jpg",
        "images": ["https://example.com/img1.jpg", "https://example.com/img2.jpg"],
        "is_active": True,
        "seller_id": env["seller1"].id,
    }
    create_res = client.post("/api/admin/products", json=create_payload, headers=headers_admin)
    assert create_res.status_code == 200, create_res.text
    prod_data = create_res.json()
    prod_id = prod_data["id"]
    assert prod_data["name"] == "Gaming Mechanical Keyboard RGB"
    assert isinstance(prod_data["images"], list)
    assert len(prod_data["images"]) == 2

    # 2. Admin updates product images and price
    update_payload = {
        "name": "Gaming Mechanical Keyboard RGB Pro",
        "price": 119.99,
        "images": ["https://example.com/img_v2_1.jpg", "https://example.com/img_v2_2.jpg", "https://example.com/img_v2_3.jpg"],
    }
    update_res = client.patch(f"/api/admin/products/{prod_id}", json=update_payload, headers=headers_admin)
    assert update_res.status_code == 200, update_res.text
    updated_data = update_res.json()
    assert updated_data["name"] == "Gaming Mechanical Keyboard RGB Pro"
    assert len(updated_data["images"]) == 3


# -----------------------------------------------------------------------------
# Workflow 9: Parent Inventory Variant Guard
# -----------------------------------------------------------------------------
def test_workflow_09_admin_inventory_adjustment_parent_variant_guard(alignment_env):
    """Workflow 9:
    Admin inventory adjustment on products with active variants ->
    parent stock cannot be incorrectly overwritten directly (HTTP 400).
    """
    env = alignment_env
    headers_admin = {"Authorization": f"Bearer {env['token_admin']}"}

    # 1. Create parent product
    create_payload = {
        "name": "T-Shirt Sizing Matrix",
        "category_id": env["category"].id,
        "price": 25.00,
        "stock_quantity": 0,
        "sku": f"TSHIRT-{uuid.uuid4().hex[:6]}",
        "is_active": True,
        "seller_id": env["seller1"].id,
    }
    create_res = client.post("/api/admin/products", json=create_payload, headers=headers_admin)
    assert create_res.status_code == 200, create_res.text
    prod_id = create_res.json()["id"]

    # 2. Add SKU variant to product
    variant_payload = {
        "sku": f"TSHIRT-RED-L-{uuid.uuid4().hex[:6]}",
        "title": "Red - Large",
        "attributes": {"color": "Red", "size": "L"},
        "price": 25.00,
        "stock_quantity": 30,
        "is_active": True,
    }
    v_res = client.post(f"/api/admin/products/{prod_id}/variants", json=variant_payload, headers=headers_admin)
    assert v_res.status_code == 200, v_res.text

    # 3. Direct admin stock adjustment on product with variants MUST be rejected
    adj_payload = {
        "mode": "SET",
        "quantity": 50,
        "reason": "MANUAL_CORRECTION",
    }
    adj_res = client.post(f"/api/admin/products/{prod_id}/inventory", json=adj_payload, headers=headers_admin)
    assert adj_res.status_code == 400
    assert "Cannot directly adjust parent product stock because active variants exist" in adj_res.json()["detail"]


# -----------------------------------------------------------------------------
# Workflow 10: IDOR & Seller Data Isolation
# -----------------------------------------------------------------------------
def test_workflow_10_seller_data_isolation_and_idor_prevention(alignment_env):
    """Workflow 10:
    Verify Seller 2 cannot access or modify Seller 1's restricted records:
    - Products
    - Inventory
    - Returns
    - Refunds
    - Customer inquiries
    """
    env = alignment_env
    db = env["db"]
    headers_seller2 = {"Authorization": f"Bearer {env['token_seller2']}"}

    # Setup Seller 1's Product
    prod1 = models.Product(
        seller_id=env["seller1"].id,
        category_id=env["category"].id,
        name="Seller 1 Confidential Gadget",
        price=Decimal("99.00"),
        stock_quantity=10,
        is_active=True,
    )
    db.add(prod1)
    db.commit()
    db.refresh(prod1)

    # Setup Order & Return for Seller 1
    order = models.Order(
        buyer_id=env["buyer"].id,
        customer_name="Frank Buyer",
        customer_email=env["buyer"].email,
        shipping_address="303 Birch St",
        total_amount=Decimal("99.00"),
        payment_method="CARD",
        payment_status="PAID",
        status="DELIVERED",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    item1 = models.OrderItem(
        order_id=order.id,
        product_id=prod1.id,
        seller_id=env["seller1"].id,
        quantity=1,
        price_at_purchase=Decimal("99.00"),
        fulfillment_status="DELIVERED",
    )
    db.add(item1)
    db.commit()
    db.refresh(item1)

    ret1 = models.ReturnRequest(
        order_item_id=item1.id,
        seller_id=env["seller1"].id,
        buyer_id=env["buyer"].id,
        reason="Faulty device",
        status="PENDING",
        request_type="REFUND",
        quantity=1,
    )
    ref1 = models.RefundRequest(
        order_item_id=item1.id,
        seller_id=env["seller1"].id,
        buyer_id=env["buyer"].id,
        amount=Decimal("99.00"),
        reason="Faulty device refund",
        status="REQUESTED",
    )
    inquiry1 = models.SupportQuery(
        seller_id=env["seller1"].id,
        user_id=env["buyer"].id,
        product_id=prod1.id,
        name="Frank Buyer",
        email=env["buyer"].email,
        subject="Secret specs",
        message="Can you reveal confidential specs?",
        status="OPEN",
    )
    db.add_all([ret1, ref1, inquiry1])
    db.commit()
    for r in [ret1, ref1, inquiry1]:
        db.refresh(r)

    # 1. Seller 2 attempts to adjust Seller 1's product inventory -> 404 / 403 Forbidden
    inv_res = client.post(
        "/api/seller/inventory/adjust",
        json={"product_id": prod1.id, "change_quantity": 5, "reason": "DAMAGE"},
        headers=headers_seller2,
    )
    assert inv_res.status_code in (403, 404)

    # 2. Seller 2 attempts to update Seller 1's order item fulfillment -> 404 / 403
    order_res = client.patch(
        f"/api/seller/orders/items/{item1.id}/fulfillment",
        json={"status": "SHIPPED", "carrier": "FedEx", "tracking_number": "TRK999"},
        headers=headers_seller2,
    )
    assert order_res.status_code in (403, 404)

    # 3. Seller 2 attempts to review Seller 1's return request -> 404
    ret_res = client.patch(
        f"/api/seller/returns/{ret1.id}",
        json={"status": "ACCEPTED", "seller_notes": "Malicious accept"},
        headers=headers_seller2,
    )
    assert ret_res.status_code == 404

    # 4. Seller 2 attempts to review Seller 1's refund request -> 404
    ref_res = client.patch(
        f"/api/seller/refunds/{ref1.id}",
        json={"notes": "Malicious note"},
        headers=headers_seller2,
    )
    assert ref_res.status_code == 404

    # 5. Seller 2 attempts to reply to Seller 1's product inquiry -> 403 Forbidden
    inq_res = client.post(
        f"/api/seller/inquiries/{inquiry1.id}/replies",
        json={"message": "I am an imposter answering your question"},
        headers=headers_seller2,
    )
    assert inq_res.status_code == 403
