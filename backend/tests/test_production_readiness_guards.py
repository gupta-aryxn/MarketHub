import os
import sys
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app import models  # noqa: E402
from app.core.auth import create_access_token  # noqa: E402
from app.db.session import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.order_service import _refresh_order_status  # noqa: E402

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_engine)
_session_factory = sessionmaker(bind=_engine, autoflush=False, autocommit=False)


@pytest.fixture(autouse=True)
def override_db():
    app.dependency_overrides[get_db] = lambda: _session_factory()
    yield
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def db_session():
    db = _session_factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    return TestClient(app)


def get_token(client: TestClient, email: str, role: str, db: Session, user_id_start: int = 7000):
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user:
        user = models.User(
            id=user_id_start,
            email=email,
            name=f"User {role}",
            role=role,
            account_status="ACTIVE",
            hashed_password="test_hash_password",
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return create_access_token(user.id), user


def test_admin_cannot_access_seller_boutique_without_application(client, db_session: Session):
    token, admin_user = get_token(client, "admin_noboutique@markethub.test", "ADMIN", db_session, 7001)
    
    # Ensure no application exists
    db_session.query(models.SellerApplication).filter(models.SellerApplication.user_id == admin_user.id).delete()
    db_session.commit()

    resp = client.get(
        "/api/seller/orders",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 403
    assert "approved seller account is required" in resp.json()["detail"].lower()
    
    # Verify no boutique application was auto-created
    app_count = db_session.query(models.SellerApplication).filter(models.SellerApplication.user_id == admin_user.id).count()
    assert app_count == 0


def test_seller_cannot_purchase_products_buyer_only(client, db_session: Session):
    seller_token, seller = get_token(client, "seller_buyer@markethub.test", "SELLER", db_session, 7002)
    
    cat = db_session.query(models.Category).first()
    if not cat:
        cat = models.Category(name="Electronics", slug="electronics")
        db_session.add(cat)
        db_session.commit()

    prod = models.Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Self Purchase Test Item",
        price=Decimal("150.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    # 1. Seller attempts to order -> 403 Forbidden (Order placement restricted to BUYER)
    payload = {
        "shipping_address": "123 Test Street",
        "shipping_phone": "9876543210",
        "shipping_city": "Mumbai",
        "shipping_state": "MH",
        "shipping_pincode": "400001",
        "payment_method": "COD",
        "direct_buy_item": {
            "product_id": prod.id,
            "quantity": 1,
        }
    }
    resp = client.post(
        "/api/orders",
        json=payload,
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert resp.status_code == 403
    assert "restricted to customer accounts with the BUYER role" in resp.json()["detail"]

    # 2. Seller attempts checkout summary -> 403 Forbidden
    resp_sum = client.post(
        "/api/checkout/summary",
        json={"direct_buy_item": {"product_id": prod.id, "quantity": 1}},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert resp_sum.status_code == 403
    assert "restricted to customer accounts with the BUYER role" in resp_sum.json()["detail"]


def test_seller_cannot_review_own_product(client, db_session: Session):
    seller_token, seller = get_token(client, "seller_reviewer@markethub.test", "SELLER", db_session, 7003)
    if not db_session.query(models.SellerApplication).filter_by(user_id=seller.id).first():
        db_session.add(models.SellerApplication(user_id=seller.id, shop_name="Reviewer Shop", status="APPROVED"))
        db_session.commit()
    
    cat = db_session.query(models.Category).first()
    prod = models.Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Self Review Test Item",
        price=Decimal("199.00"),
        stock_quantity=5,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    resp = client.post(
        f"/api/products/{prod.id}/reviews",
        json={"rating": 5, "title": "Great Product", "comment": "Best product ever made by myself"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert resp.status_code == 400
    assert "Sellers cannot submit reviews on their own products" in resp.json()["detail"]


def test_review_author_cannot_upvote_own_review(client, db_session: Session):
    buyer_token, buyer = get_token(client, "buyer_upvoter@markethub.test", "BUYER", db_session, 7004)
    seller_token, seller = get_token(client, "seller_for_upvote@markethub.test", "SELLER", db_session, 7005)
    
    cat = db_session.query(models.Category).first()
    prod = models.Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Review Upvote Item",
        price=Decimal("99.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    # Buyer submits review
    review = models.ProductReview(
        product_id=prod.id,
        user_id=buyer.id,
        user_name=buyer.name,
        rating=5,
        title="Awesome item",
        comment="Really loved the quality",
        helpful_count=0,
    )
    db_session.add(review)
    db_session.commit()
    db_session.refresh(review)

    # Buyer tries to upvote own review
    resp = client.post(
        f"/api/products/{prod.id}/reviews/{review.id}/helpful",
        headers={"Authorization": f"Bearer {buyer_token}"}
    )
    assert resp.status_code == 400
    assert "Authors cannot vote their own reviews as helpful" in resp.json()["detail"]


def test_admin_routine_fulfillment_rejected(client, db_session: Session):
    admin_token, admin_user = get_token(client, "admin_routine@markethub.test", "ADMIN", db_session, 7006)
    buyer_token, buyer = get_token(client, "buyer_routine@markethub.test", "BUYER", db_session, 7007)
    seller_token, seller = get_token(client, "seller_routine@markethub.test", "SELLER", db_session, 7008)

    cat = db_session.query(models.Category).first()
    prod = models.Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Admin Routine Item",
        price=Decimal("250.00"),
        stock_quantity=20,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    order = models.Order(
        order_number="MH-ORD-7001",
        buyer_id=buyer.id,
        customer_name="Buyer Customer",
        customer_email=buyer.email,
        shipping_address="456 Elm Street",
        subtotal=Decimal("250.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("250.00"),
        status="PROCESSING",
        payment_status="PENDING",
        payment_method="COD",
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    # Attempt to change status via removed admin status endpoint -> must fail (404/405)
    for target_st in ["PROCESSING", "SHIPPED", "DELIVERED", "CONFIRMED", "CANCELLED"]:
        resp = client.patch(
            f"/api/admin/orders/{order.id}/status",
            json={"status": target_st, "reason": "Admin modification attempt"},
            headers={"Authorization": f"Bearer {admin_token}"}
        )
        assert resp.status_code in (404, 405)

    # Verify order status was NOT changed in database
    db_session.refresh(order)
    assert order.status == "PROCESSING"


def test_admin_order_monitoring_read_only(client, db_session: Session):
    admin_token, admin_user = get_token(client, "admin_readonly@markethub.test", "ADMIN", db_session, 7009)
    buyer_token, buyer = get_token(client, "buyer_readonly@markethub.test", "BUYER", db_session, 7010)
    seller_token, seller = get_token(client, "seller_readonly@markethub.test", "SELLER", db_session, 7011)

    cat = db_session.query(models.Category).first()
    prod = models.Product(
        seller_id=seller.id,
        category_id=cat.id,
        name="Admin ReadOnly Item",
        price=Decimal("500.00"),
        stock_quantity=10,
        is_active=True,
        moderation_status="APPROVED",
    )
    db_session.add(prod)
    db_session.commit()
    db_session.refresh(prod)

    order = models.Order(
        order_number="MH-ORD-7002",
        buyer_id=buyer.id,
        customer_name="ReadOnly Buyer",
        customer_email=buyer.email,
        shipping_address="789 Maple Rd",
        subtotal=Decimal("500.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("500.00"),
        status="PROCESSING",
        payment_status="PAID",
        payment_method="PREPAID_PENDING",
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    item = models.OrderItem(
        order_id=order.id,
        seller_id=seller.id,
        product_id=prod.id,
        product_name_snapshot=prod.name,
        quantity=2,
        price_at_purchase=prod.price,
        subtotal=Decimal("1000.00"),
        fulfillment_status="PROCESSING",
    )
    db_session.add(item)
    db_session.commit()

    # 1. Admin can list orders (read-only)
    resp_list = client.get("/api/admin/orders", headers={"Authorization": f"Bearer {admin_token}"})
    assert resp_list.status_code == 200
    list_data = resp_list.json()
    assert "orders" in list_data
    assert list_data["total"] >= 1

    # 2. Admin can retrieve order details (read-only)
    resp_detail = client.get(f"/api/admin/orders/{order.id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert resp_detail.status_code == 200
    detail_data = resp_detail.json()
    assert detail_data["id"] == order.id
    assert detail_data["order_number"] == "MH-ORD-7002"
    assert detail_data["status"] == "PROCESSING"
    assert detail_data["payment_status"] == "PAID"
    assert len(detail_data["items"]) == 1
    assert detail_data["items"][0]["fulfillment_status"] == "PROCESSING"

    # 3. Admin cannot mutate or cancel order
    resp_patch = client.patch(
        f"/api/admin/orders/{order.id}/status",
        json={"status": "CANCELLED", "reason": "Administrative cancellation attempt"},
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert resp_patch.status_code in (404, 405)


def test_admin_refund_processed_gateway_gatekeeper(client, db_session: Session):
    admin_token, admin_user = get_token(client, "admin_gatekeeper@markethub.test", "ADMIN", db_session, 7012)
    buyer_token, buyer = get_token(client, "buyer_ref@markethub.test", "BUYER", db_session, 7013)
    seller_token, seller = get_token(client, "seller_ref@markethub.test", "SELLER", db_session, 7014)

    order = models.Order(
        order_number="MH-ORD-7003",
        buyer_id=buyer.id,
        customer_name="Ref Buyer",
        customer_email=buyer.email,
        shipping_address="101 Pine St",
        subtotal=Decimal("100.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("100.00"),
        status="CANCELLED",
        payment_status="PAID",
        payment_method="PREPAID_PENDING",
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)

    ref = models.RefundRequest(
        order_item_id=99999,
        seller_id=seller.id,
        buyer_id=buyer.id,
        amount=Decimal("100.00"),
        reason="Admin return test",
        status="REQUESTED",
    )
    db_session.add(ref)
    db_session.commit()
    db_session.refresh(ref)

    # Admin tries to jump REQUESTED -> PROCESSED directly
    resp = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={"status": "PROCESSED", "notes": "Manual approval without gateway"},
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert resp.status_code == 409
    assert "Invalid RefundRequest transition" in resp.json()["detail"]

    # Admin can still approve
    resp_approve = client.patch(
        f"/api/admin/refunds/{ref.id}",
        json={"status": "APPROVED", "notes": "Approved by management"},
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert resp_approve.status_code == 200
    assert resp_approve.json()["status"] == "APPROVED"


def test_seller_cannot_authorize_or_process_refunds(client, db_session: Session):
    seller_token, seller = get_token(client, "seller_no_refund_auth@markethub.test", "SELLER", db_session, 7015)
    
    # Create seller application
    s_app = models.SellerApplication(user_id=seller.id, shop_name="Seller No Refund", status="APPROVED")
    db_session.add(s_app)
    db_session.commit()

    ref = models.RefundRequest(
        order_item_id=88888,
        seller_id=seller.id,
        buyer_id=7013,
        amount=Decimal("75.00"),
        reason="Seller refund test",
        status="REQUESTED",
    )
    db_session.add(ref)
    db_session.commit()
    db_session.refresh(ref)

    # Seller attempts to APPROVE refund -> 403 Forbidden
    resp_approve = client.patch(
        f"/api/seller/refunds/{ref.id}",
        json={"status": "APPROVED", "notes": "Seller approved"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert resp_approve.status_code == 403
    assert "Merchants cannot authorize, approve, reject, or disburse financial refunds" in resp_approve.json()["detail"]

    # Seller attempts to REJECT refund -> 403 Forbidden
    resp_reject = client.patch(
        f"/api/seller/refunds/{ref.id}",
        json={"status": "REJECTED", "notes": "Seller rejected"},
        headers={"Authorization": f"Bearer {seller_token}"}
    )
    assert resp_reject.status_code == 403
    assert "strictly reserved for Platform Administrators" in resp_reject.json()["detail"]


def test_exhaustive_multi_vendor_order_fulfillment_states(db_session: Session):
    """Test all meaningful combinations of OrderItems and verify parent Order status calculation."""
    order = models.Order(
        order_number="MH-ORD-EXHAUSTIVE",
        buyer_id=7004,
        customer_name="Exhaustive Test",
        customer_email="exhaustive@test.com",
        shipping_address="123 Test Ave",
        subtotal=Decimal("300.00"),
        shipping_fee=Decimal("0.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("300.00"),
        status="PROCESSING",
    )

    def make_items(statuses: list[str]) -> list[models.OrderItem]:
        items = []
        for idx, st in enumerate(statuses, 1):
            items.append(
                models.OrderItem(
                    id=idx,
                    order_id=order.id,
                    seller_id=idx,
                    product_id=idx,
                    quantity=1,
                    price_at_purchase=Decimal("100.00"),
                    fulfillment_status=st,
                )
            )
        return items

    # Scenario 1: All processing
    items1 = make_items(["PROCESSING", "PROCESSING"])
    _refresh_order_status(order, items1)
    assert order.status == "PROCESSING"

    # Scenario 2: Partial shipped (PROCESSING + SHIPPED)
    items2 = make_items(["PROCESSING", "SHIPPED"])
    _refresh_order_status(order, items2)
    assert order.status == "SHIPPED"

    # Scenario 3: Partial delivered (PROCESSING + DELIVERED)
    items3 = make_items(["PROCESSING", "DELIVERED"])
    _refresh_order_status(order, items3)
    assert order.status == "SHIPPED"

    # Scenario 4: All delivered
    items4 = make_items(["DELIVERED", "DELIVERED"])
    _refresh_order_status(order, items4)
    assert order.status == "DELIVERED"

    # Scenario 5: Partial cancelled (CANCELLED + PROCESSING)
    items5a = make_items(["CANCELLED", "PROCESSING"])
    _refresh_order_status(order, items5a)
    assert order.status == "PROCESSING"

    # Scenario 6: Partial cancelled (CANCELLED + SHIPPED)
    items5b = make_items(["CANCELLED", "SHIPPED"])
    _refresh_order_status(order, items5b)
    assert order.status == "SHIPPED"

    # Scenario 7: Partial cancelled (CANCELLED + DELIVERED)
    items5c = make_items(["CANCELLED", "DELIVERED"])
    _refresh_order_status(order, items5c)
    assert order.status == "DELIVERED"

    # Scenario 8: All cancelled
    items6 = make_items(["CANCELLED", "CANCELLED"])
    _refresh_order_status(order, items6)
    assert order.status == "CANCELLED"

    # Scenario 9: Mixed shipped, delivered and processing
    items7 = make_items(["PROCESSING", "SHIPPED", "DELIVERED"])
    _refresh_order_status(order, items7)
    assert order.status == "SHIPPED"
