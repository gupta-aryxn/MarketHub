"""Unit and route integration tests for the centralized strict state machine."""

import uuid
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.auth import create_access_token
from app.db.session import Base, get_db
from app.main import app
from app.models.order import Order, OrderItem, RefundRequest, ReturnRequest
from app.models.product import Category, Product
from app.models.user import SellerApplication, User
from app.services.state_machine import (
    ORDER_ITEM_TRANSITIONS,
    REFUND_REQUEST_TRANSITIONS,
    RETURN_REQUEST_TRANSITIONS,
    SELLER_APPLICATION_TRANSITIONS,
    validate_transition,
)


@pytest.mark.parametrize(
    "current,target",
    [
        ("PENDING", "PROCESSING"),
        ("PENDING", "CANCELLED"),
        ("PROCESSING", "READY_TO_SHIP"),
        ("PROCESSING", "SHIPPED"),
        ("PROCESSING", "CANCELLED"),
        ("READY_TO_SHIP", "SHIPPED"),
        ("READY_TO_SHIP", "CANCELLED"),
        ("SHIPPED", "DELIVERED"),
    ],
)
def test_order_item_allowed_transitions(current: str, target: str):
    validate_transition("OrderItem", current, target, ORDER_ITEM_TRANSITIONS)


@pytest.mark.parametrize(
    "current,target",
    [
        ("DELIVERED", "PENDING"),
        ("DELIVERED", "PROCESSING"),
        ("DELIVERED", "CANCELLED"),
        ("CANCELLED", "SHIPPED"),
        ("CANCELLED", "PROCESSING"),
        ("SHIPPED", "CANCELLED"),
        ("SHIPPED", "PROCESSING"),
        ("PENDING", "DELIVERED"),
    ],
)
def test_order_item_disallowed_transitions(current: str, target: str):
    with pytest.raises(HTTPException) as exc_info:
        validate_transition("OrderItem", current, target, ORDER_ITEM_TRANSITIONS)
    detail = str(exc_info.value.detail)
    assert current in detail
    assert target in detail


@pytest.mark.parametrize(
    "current,target",
    [
        ("PENDING", "ACCEPTED"),
        ("PENDING", "REJECTED"),
        ("PENDING", "CANCELLED"),
        ("ACCEPTED", "PICKUP_IN_PROGRESS"),
        ("ACCEPTED", "RECEIVED"),
        ("ACCEPTED", "CANCELLED"),
        ("PICKUP_IN_PROGRESS", "RECEIVED"),
        ("PICKUP_IN_PROGRESS", "CANCELLED"),
        ("RECEIVED", "INSPECTION"),
        ("RECEIVED", "APPROVED"),
        ("RECEIVED", "REJECTED"),
        ("INSPECTION", "APPROVED"),
        ("INSPECTION", "REJECTED"),
    ],
)
def test_return_request_allowed_transitions(current: str, target: str):
    validate_transition("ReturnRequest", current, target, RETURN_REQUEST_TRANSITIONS)


@pytest.mark.parametrize(
    "current,target",
    [
        ("APPROVED", "PENDING"),
        ("APPROVED", "REJECTED"),
        ("REJECTED", "ACCEPTED"),
        ("REJECTED", "APPROVED"),
        ("CANCELLED", "ACCEPTED"),
        ("PENDING", "APPROVED"),
        ("INSPECTION", "PENDING"),
    ],
)
def test_return_request_disallowed_transitions(current: str, target: str):
    with pytest.raises(HTTPException) as exc_info:
        validate_transition("ReturnRequest", current, target, RETURN_REQUEST_TRANSITIONS)
    detail = str(exc_info.value.detail)
    assert current in detail
    assert target in detail


@pytest.mark.parametrize(
    "current,target",
    [
        ("DRAFT", "DRAFT"),
        ("DRAFT", "PENDING"),
        ("PENDING", "APPROVED"),
        ("PENDING", "REJECTED"),
        ("REJECTED", "DRAFT"),
        ("REJECTED", "PENDING"),
    ],
)
def test_seller_application_allowed_transitions(current: str, target: str):
    validate_transition("SellerApplication", current, target, SELLER_APPLICATION_TRANSITIONS)


@pytest.mark.parametrize(
    "current,target",
    [
        ("APPROVED", "PENDING"),
        ("APPROVED", "REJECTED"),
        ("DRAFT", "APPROVED"),
        ("PENDING", "DRAFT"),
    ],
)
def test_seller_application_disallowed_transitions(current: str, target: str):
    with pytest.raises(HTTPException) as exc_info:
        validate_transition("SellerApplication", current, target, SELLER_APPLICATION_TRANSITIONS)
    detail = str(exc_info.value.detail)
    assert current in detail
    assert target in detail


@pytest.mark.parametrize(
    "current,target",
    [
        ("REQUESTED", "APPROVED"),
        ("REQUESTED", "PROCESSED"),
        ("REQUESTED", "REJECTED"),
        ("APPROVED", "PROCESSED"),
        ("APPROVED", "REJECTED"),
    ],
)
def test_refund_request_allowed_transitions(current: str, target: str):
    validate_transition("RefundRequest", current, target, REFUND_REQUEST_TRANSITIONS)


@pytest.mark.parametrize(
    "current,target",
    [
        ("PROCESSED", "REQUESTED"),
        ("PROCESSED", "APPROVED"),
        ("PROCESSED", "REJECTED"),
        ("REJECTED", "APPROVED"),
        ("REJECTED", "PROCESSED"),
    ],
)
def test_refund_request_disallowed_transitions(current: str, target: str):
    with pytest.raises(HTTPException) as exc_info:
        validate_transition("RefundRequest", current, target, REFUND_REQUEST_TRANSITIONS, status_code=409)
    detail = str(exc_info.value.detail)
    assert current in detail
    assert target in detail


def test_routes_reject_invalid_state_transitions_without_mutating_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    db = TestingSessionLocal()
    try:
        admin = User(name="Admin", email=f"admin_{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", role="ADMIN")
        seller = User(name="Seller", email=f"seller_{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", role="SELLER")
        buyer = User(name="Buyer", email=f"buyer_{uuid.uuid4().hex[:6]}@example.com", hashed_password="x", role="BUYER")
        db.add_all([admin, seller, buyer])
        db.flush()

        app_record = SellerApplication(
            user_id=seller.id,
            shop_name="State Machine Shop",
            business_email="sm@example.com",
            status="APPROVED",
        )
        cat = Category(name="SM Cat", slug=f"sm-cat-{uuid.uuid4().hex[:4]}")
        db.add_all([app_record, cat])
        db.flush()

        prod = Product(
            seller_id=seller.id,
            category_id=cat.id,
            name="SM Product",
            price=Decimal("100.00"),
            stock_quantity=10,
            is_active=True,
            moderation_status="APPROVED",
        )
        db.add(prod)
        db.flush()

        order = Order(
            order_number=f"MH-SM-{uuid.uuid4().hex[:6]}",
            buyer_id=buyer.id,
            customer_name="Buyer",
            customer_email=buyer.email,
            shipping_address="123 St",
            total_amount=Decimal("100.00"),
            payment_method="COD",
            payment_status="PENDING",
            status="DELIVERED",
        )
        db.add(order)
        db.flush()

        delivered_item = OrderItem(
            order_id=order.id,
            product_id=prod.id,
            seller_id=seller.id,
            quantity=1,
            price_at_purchase=Decimal("100.00"),
            subtotal=Decimal("100.00"),
            fulfillment_status="DELIVERED",
        )
        cancelled_item = OrderItem(
            order_id=order.id,
            product_id=prod.id,
            seller_id=seller.id,
            quantity=1,
            price_at_purchase=Decimal("100.00"),
            subtotal=Decimal("100.00"),
            fulfillment_status="CANCELLED",
        )
        db.add_all([delivered_item, cancelled_item])
        db.flush()

        rejected_return = ReturnRequest(
            order_item_id=delivered_item.id,
            seller_id=seller.id,
            buyer_id=buyer.id,
            quantity=1,
            reason="Defective",
            request_type="RETURN",
            status="REJECTED",
        )
        db.add(rejected_return)
        processed_refund = RefundRequest(
            order_item_id=delivered_item.id,
            seller_id=seller.id,
            buyer_id=buyer.id,
            amount=Decimal("100.00"),
            reason="Already processed",
            status="PROCESSED",
        )
        db.add(processed_refund)
        db.commit()

        admin_id, seller_id = admin.id, seller.id
        app_id = app_record.id
        delivered_item_id, cancelled_item_id = delivered_item.id, cancelled_item.id
        rejected_return_id = rejected_return.id
        processed_refund_id = processed_refund.id
    finally:
        db.close()

    def override_get_db():
        s = TestingSessionLocal()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    admin_token = create_access_token(admin_id)
    seller_token = create_access_token(seller_id)

    try:
        # 1. OrderItem: DELIVERED -> PENDING (invalid)
        r1 = client.patch(
            f"/api/seller/orders/{delivered_item_id}/fulfillment",
            json={"fulfillment_status": "PENDING"},
            headers={"Authorization": f"Bearer {seller_token}"},
        )
        assert r1.status_code == 400
        assert "DELIVERED" in r1.json()["detail"]

        # 2. OrderItem: CANCELLED -> SHIPPED (invalid)
        r2 = client.patch(
            f"/api/seller/orders/{cancelled_item_id}/fulfillment",
            json={"fulfillment_status": "SHIPPED"},
            headers={"Authorization": f"Bearer {seller_token}"},
        )
        assert r2.status_code == 400
        assert "CANCELLED" in r2.json()["detail"]

        # 3. ReturnRequest: REJECTED -> ACCEPTED (invalid)
        r3 = client.patch(
            f"/api/seller/returns/{rejected_return_id}",
            json={"status": "ACCEPTED"},
            headers={"Authorization": f"Bearer {seller_token}"},
        )
        assert r3.status_code == 409
        assert "REJECTED" in r3.json()["detail"]

        # 4. SellerApplication: APPROVED -> REJECTED (invalid)
        r4 = client.patch(
            f"/api/admin/seller-applications/{app_id}",
            json={"status": "REJECTED", "rejection_reason": "Attempting invalid downgrade"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r4.status_code == 409
        assert "APPROVED" in r4.json()["detail"]

        # 5. RefundRequest: PROCESSED -> APPROVED (invalid)
        r5 = client.patch(
            f"/api/admin/refunds/{processed_refund_id}",
            json={"status": "APPROVED"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r5.status_code == 409
        assert "PROCESSED" in r5.json()["detail"]

        # Verify DB state remained untouched
        verify_db = TestingSessionLocal()
        try:
            db_delivered = verify_db.query(OrderItem).filter(OrderItem.id == delivered_item_id).first()
            db_cancelled = verify_db.query(OrderItem).filter(OrderItem.id == cancelled_item_id).first()
            db_return = verify_db.query(ReturnRequest).filter(ReturnRequest.id == rejected_return_id).first()
            db_app = verify_db.query(SellerApplication).filter(SellerApplication.id == app_id).first()
            db_refund = verify_db.query(RefundRequest).filter(RefundRequest.id == processed_refund_id).first()

            assert db_delivered is not None and db_delivered.fulfillment_status == "DELIVERED"
            assert db_cancelled is not None and db_cancelled.fulfillment_status == "CANCELLED"
            assert db_return is not None and db_return.status == "REJECTED"
            assert db_app is not None and db_app.status == "APPROVED"
            assert db_refund is not None and db_refund.status == "PROCESSED"
        finally:
            verify_db.close()
    finally:
        app.dependency_overrides.pop(get_db, None)
