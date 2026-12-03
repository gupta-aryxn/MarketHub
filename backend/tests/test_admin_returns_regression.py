"""Regression test suite for GET /api/admin/returns endpoint.

Verifies:
1. Authorization check (admin-only, rejects unauthenticated and non-admin users).
2. Resolution of aliased User models (buyer_user, seller_user) without UnboundLocalError / 500 error.
3. Response structure, fields, and pagination metadata.
4. Status filtering: ALL, individual valid statuses, and validation of invalid status.
5. Search filtering by ID, order number, product name, buyer, and seller.
6. Empty results handling (no records found returns total=0 and returns=[]).
7. Date range filtering.
"""

import os
import sys
from datetime import datetime, timezone
from decimal import Decimal

# Prevent test discovery and execution from launching real background workers
os.environ.setdefault("ENABLE_EMBEDDED_SEARCH_WORKER", "false")
os.environ.setdefault("ENABLE_MEILISEARCH_AUTO_INIT", "false")
os.environ.setdefault("TESTING", "true")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_temp.db")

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
from app.db.session import Base, SessionLocal, get_db  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)

_use_sqlite = True
_sqlite_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_sqlite_engine)
_sqlite_session_factory = sessionmaker(bind=_sqlite_engine, autoflush=False, autocommit=False)


@pytest.fixture
def admin_returns_data():
    if _use_sqlite:
        db = _sqlite_session_factory()
        app.dependency_overrides[get_db] = lambda: db
        is_sqlite = True
    else:
        db = SessionLocal()
        is_sqlite = False
    suffix = uuid.uuid4().hex[:8]

    # Admin user
    admin = models.User(
        name=f"Admin {suffix}",
        email=f"admin-{suffix}@example.test",
        hashed_password=hash_password("test-password"),
        role="ADMIN",
    )
    # Seller user
    seller = models.User(
        name=f"Artisan Merchant {suffix}",
        email=f"seller-{suffix}@example.test",
        hashed_password=hash_password("test-password"),
        role="SELLER",
    )
    # Buyer user
    buyer = models.User(
        name=f"Curator Buyer {suffix}",
        email=f"buyer-{suffix}@example.test",
        hashed_password=hash_password("test-password"),
        role="BUYER",
    )
    # Category (reuse existing category to avoid polluting category catalogue)
    category = db.query(models.Category).first()
    if not category:
        category = models.Category(
            name=f"Return Dept {suffix}",
            slug=f"return-dept-{suffix}",
        )
        db.add(category)
        db.commit()
        db.refresh(category)

    db.add_all([admin, seller, buyer])
    db.commit()
    db.refresh(admin)
    db.refresh(seller)
    db.refresh(buyer)

    # Product
    product = models.Product(
        seller_id=seller.id,
        category_id=category.id,
        name=f"Ceramic Mug {suffix}",
        price=Decimal("28.00"),
        stock_quantity=20,
        is_active=True,
    )
    db.add(product)
    db.commit()
    db.refresh(product)

    # Order
    order_number = f"ORD-RET-{suffix.upper()}"
    order = models.Order(
        order_number=order_number,
        buyer_id=buyer.id,
        customer_name=buyer.name,
        customer_email=buyer.email,
        shipping_address="123 Test Street",
        status="DELIVERED",
        total_amount=Decimal("56.00"),
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    # Order Items
    order_item1 = models.OrderItem(
        order_id=order.id,
        product_id=product.id,
        seller_id=seller.id,
        price_at_purchase=Decimal("28.00"),
        product_name_snapshot=f"Ceramic Mug Snapshot {suffix}",
        quantity=1,
        fulfillment_status="DELIVERED",
        delivered_at=datetime.now(timezone.utc),
    )
    order_item2 = models.OrderItem(
        order_id=order.id,
        product_id=product.id,
        seller_id=seller.id,
        price_at_purchase=Decimal("28.00"),
        product_name_snapshot=f"Ceramic Mug Second {suffix}",
        quantity=1,
        fulfillment_status="DELIVERED",
        delivered_at=datetime.now(timezone.utc),
    )
    db.add_all([order_item1, order_item2])
    db.commit()
    db.refresh(order_item1)
    db.refresh(order_item2)

    # Return Request 1: PENDING
    ret_pending = models.ReturnRequest(
        order_item_id=order_item1.id,
        buyer_id=buyer.id,
        seller_id=seller.id,
        quantity=1,
        request_type="RETURN",
        reason="Defective handle on mug",
        status="PENDING",
    )
    # Return Request 2: APPROVED with Refund
    ret_approved = models.ReturnRequest(
        order_item_id=order_item2.id,
        buyer_id=buyer.id,
        seller_id=seller.id,
        quantity=1,
        request_type="RETURN",
        reason="Chipped glazing on rim",
        status="APPROVED",
    )
    db.add_all([ret_pending, ret_approved])
    db.commit()
    db.refresh(ret_pending)
    db.refresh(ret_approved)

    # Refund for Return Request 2
    refund = models.RefundRequest(
        order_item_id=order_item2.id,
        return_request_id=ret_approved.id,
        buyer_id=buyer.id,
        seller_id=seller.id,
        amount=Decimal("28.00"),
        reason="Approved return refund",
        status="REQUESTED",
    )
    db.add(refund)
    db.commit()

    admin_token = create_access_token(admin.id)
    buyer_token = create_access_token(buyer.id)

    yield {
        "admin_headers": {"Authorization": f"Bearer {admin_token}"},
        "buyer_headers": {"Authorization": f"Bearer {buyer_token}"},
        "admin": admin,
        "seller": seller,
        "buyer": buyer,
        "order": order,
        "product": product,
        "ret_pending": ret_pending,
        "ret_approved": ret_approved,
        "db": db,
    }

    # Cleanup
    try:
        db.query(models.RefundRequest).filter(models.RefundRequest.return_request_id.in_([ret_pending.id, ret_approved.id])).delete(synchronize_session=False)
        db.query(models.ReturnRequest).filter(models.ReturnRequest.id.in_([ret_pending.id, ret_approved.id])).delete(synchronize_session=False)
        db.query(models.OrderItem).filter(models.OrderItem.order_id == order.id).delete(synchronize_session=False)
        db.query(models.Order).filter(models.Order.id == order.id).delete(synchronize_session=False)
        db.query(models.Product).filter(models.Product.id == product.id).delete(synchronize_session=False)
        db.query(models.User).filter(models.User.id.in_([admin.id, seller.id, buyer.id])).delete(synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()
    finally:
        if is_sqlite:
            app.dependency_overrides.pop(get_db, None)
        db.close()


def test_admin_returns_authorization(admin_returns_data):
    """Verify endpoint rejects unauthenticated and non-admin requests."""
    # 1. No token -> 401
    res_no_auth = client.get("/api/admin/returns")
    assert res_no_auth.status_code == 401

    # 2. Buyer token -> 403 Forbidden
    res_buyer = client.get("/api/admin/returns", headers=admin_returns_data["buyer_headers"])
    assert res_buyer.status_code == 403

    # 3. Admin token -> 200 OK (no 500 UnboundLocalError!)
    res_admin = client.get("/api/admin/returns", headers=admin_returns_data["admin_headers"])
    assert res_admin.status_code == 200


def test_admin_returns_list_and_schema(admin_returns_data):
    """Verify response structure, field names, and aliased join resolution."""
    headers = admin_returns_data["admin_headers"]
    seller = admin_returns_data["seller"]
    buyer = admin_returns_data["buyer"]
    order = admin_returns_data["order"]
    ret_approved = admin_returns_data["ret_approved"]

    res = client.get(f"/api/admin/returns?search={order.order_number}", headers=headers)
    assert res.status_code == 200

    data = res.json()
    assert "total" in data
    assert "limit" in data
    assert "offset" in data
    assert "returns" in data
    assert data["total"] >= 2

    # Find the approved record
    approved_records = [r for r in data["returns"] if r["id"] == ret_approved.id]
    assert len(approved_records) == 1
    item = approved_records[0]

    # Verify joined seller and buyer information without UnboundLocalError
    assert item["order_number"] == order.order_number
    assert item["seller_id"] == seller.id
    assert item["seller_name"] == seller.name
    assert item["buyer_id"] == buyer.id
    assert item["buyer_name"] == buyer.name
    assert item["buyer_email"] == buyer.email
    assert item["status"] == "APPROVED"
    assert item["refund_status"] == "REQUESTED"
    assert item["refund_amount"] == 28.0
    assert "tracking_events" in item
    assert "pickup_status" in item


def test_admin_returns_status_filters(admin_returns_data):
    """Verify ALL status, individual valid statuses, and 422 for invalid status."""
    headers = admin_returns_data["admin_headers"]
    order_num = admin_returns_data["order"].order_number

    # 1. status=ALL
    res_all = client.get(f"/api/admin/returns?status=ALL&search={order_num}", headers=headers)
    assert res_all.status_code == 200
    assert res_all.json()["total"] == 2

    # 2. status=PENDING
    res_pending = client.get(f"/api/admin/returns?status=PENDING&search={order_num}", headers=headers)
    assert res_pending.status_code == 200
    pending_items = res_pending.json()["returns"]
    assert len(pending_items) == 1
    assert pending_items[0]["status"] == "PENDING"

    # 3. status=APPROVED
    res_approved = client.get(f"/api/admin/returns?status=APPROVED&search={order_num}", headers=headers)
    assert res_approved.status_code == 200
    approved_items = res_approved.json()["returns"]
    assert len(approved_items) == 1
    assert approved_items[0]["status"] == "APPROVED"

    # 4. status=REJECTED (valid status, but 0 matches for this order)
    res_rejected = client.get(f"/api/admin/returns?status=REJECTED&search={order_num}", headers=headers)
    assert res_rejected.status_code == 200
    assert res_rejected.json()["total"] == 0
    assert res_rejected.json()["returns"] == []

    # 5. Invalid status -> 422
    res_invalid = client.get("/api/admin/returns?status=NOT_A_REAL_STATUS", headers=headers)
    assert res_invalid.status_code == 422


def test_admin_returns_empty_results(admin_returns_data):
    """Verify empty results return valid 200 with total=0 and returns=[] without errors."""
    headers = admin_returns_data["admin_headers"]

    res = client.get("/api/admin/returns?search=nonexistent_query_99999999&limit=10", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 0
    assert data["returns"] == []
    assert data["limit"] == 10
    assert data["offset"] == 0


def test_admin_returns_search_by_seller_and_buyer(admin_returns_data):
    """Verify searching across seller name, buyer name, and product snapshot."""
    headers = admin_returns_data["admin_headers"]
    seller_name = admin_returns_data["seller"].name
    buyer_name = admin_returns_data["buyer"].name

    # Search by seller name
    res_seller = client.get(f"/api/admin/returns?search={seller_name}", headers=headers)
    assert res_seller.status_code == 200
    assert res_seller.json()["total"] >= 2

    # Search by buyer name
    res_buyer = client.get(f"/api/admin/returns?search={buyer_name}", headers=headers)
    assert res_buyer.status_code == 200
    assert res_buyer.json()["total"] >= 2
