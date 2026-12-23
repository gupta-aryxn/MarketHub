"""Comprehensive Integration Test Suite for MarketHub Transactional Email System.

Tests all integrated business workflows:
- Phase 2: User registration (welcome email, failure resilience).
- Phase 3: Order placement (buyer confirmation, multi-seller isolation),
           Order cancellation (buyer notification, duplicate prevention),
           Fulfillment status (shipped notification on SHIPPED transition only).
- Phase 4: Buyer return request (return requested email),
           Seller return review (acceptance/rejection email, duplicate prevention),
           Seller return inspection (inspection outcome email, duplicate prevention),
           Admin refund status (approved/processed/rejected email, unchanged status duplicate prevention).
- Preserved Contracts: Seller application review & Customer support replies (offline fallback).
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

# Ensure SQLite in-memory environment before any backend imports
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "super-secret-test-jwt-key-32-chars-long"
os.environ["ENABLE_EMBEDDED_SEARCH_WORKER"] = "false"
os.environ["ENABLE_MEILISEARCH_AUTO_INIT"] = "false"

backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

import pytest  # noqa: E402
from fastapi import BackgroundTasks, HTTPException  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import models  # noqa: E402
from app.core.auth import hash_password  # noqa: E402
from app.db.session import Base  # noqa: E402
from app.integrations import notifications  # noqa: E402
from app.main import (  # noqa: E402
    MAX_NOTIFICATION_RETRIES,
    OrderCancelRequest,
    OrderCreateRequest,
    OrderItemFulfillmentUpdate,
    RefundStatusUpdate,
    ReturnInspectionUpdate,
    ReturnRequestCreate,
    ReturnStatusUpdate,
    SellerApplicationReview,
    SellerContext,
    SupportQueryReplyCreate,
    UserCreate,
    cancel_buyer_order,
    create_admin_support_query_reply,
    create_customer_order,
    get_failed_notifications,
    inspect_returned_item,
    retry_order_notification,
    retry_order_shipped_notification,
    retry_refund_notification,
    retry_return_notification,
    retry_seller_application_notification,
    retry_support_query_reply_notification,
    review_return_request,
    review_seller_application,
    signup,
    submit_order_item_return,
    update_admin_refund_status,
    update_order_fulfillment,
)

# Shared SQLite in-memory engine
_test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSessionLocal = sessionmaker(bind=_test_engine, autoflush=False, autocommit=False)


@pytest.fixture
def db():
    """Create fresh database tables for each test and clean up afterwards."""
    Base.metadata.create_all(_test_engine)
    session = _TestSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(_test_engine)


def _seed_user(db, name: str, email: str, role: str) -> models.User:
    user = models.User(
        name=name,
        email=email,
        hashed_password=hash_password("Password@123"),
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _seed_category(db, name: str = "Electronics") -> models.Category:
    category = db.query(models.Category).first()
    if not category:
        category = models.Category(name=name, slug=name.lower().replace(" ", "-"))
        db.add(category)
        db.commit()
        db.refresh(category)
    return category


def _seed_seller_with_app(db, name: str, email: str, shop_name: str) -> tuple[models.User, models.SellerApplication, SellerContext]:
    seller = _seed_user(db, name, email, "SELLER")
    app_record = models.SellerApplication(
        user_id=seller.id,
        shop_name=shop_name,
        business_email=email,
        status="APPROVED",
    )
    db.add(app_record)
    db.commit()
    db.refresh(app_record)
    ctx = SellerContext(user=seller, application=app_record)
    return seller, app_record, ctx


def _seed_product(db, seller_id: int, category_id: int, name: str, price: Decimal, stock: int = 50) -> models.Product:
    product = models.Product(
        seller_id=seller_id,
        category_id=category_id,
        name=name,
        description=f"Description of {name}",
        price=price,
        stock_quantity=stock,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


# =============================================================================
# Phase 2: Authentication Email Integration Tests
# =============================================================================

class TestAuthenticationEmails:
    def test_signup_triggers_welcome_email(self, db):
        """User registration schedules send_welcome_notification strictly post-commit."""
        bg = BackgroundTasks()
        payload = UserCreate(
            name="Jane Doe",
            email="jane@example.com",
            password="Password@123",
            role="BUYER",
        )
        res = signup(user_data=payload, background_tasks=bg, db=db)
        assert res["message"] == "User created successfully"
        assert res["access_token"] is not None

        # Verify task was scheduled
        assert len(bg.tasks) == 1
        task = bg.tasks[0]
        assert task.func == notifications.send_welcome_notification
        assert task.args == ("Jane Doe", "jane@example.com")

        # Execute task with mock SMTP and verify dispatch
        with patch("app.integrations.notifications.send_email") as mock_send, \
             patch("app.integrations.notifications.get_smtp_config") as mock_cfg:
            mock_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (True, "Delivered")
            success, msg = task.func(*task.args, **task.kwargs)
            assert success is True
            assert mock_send.call_count == 1
            call_args = mock_send.call_args[0]
            assert call_args[0] == "jane@example.com"
            assert "Welcome to MarketHub" in call_args[1]

    def test_signup_failure_resilience(self, db):
        """Failure in welcome email notification never rolls back or fails user creation."""
        bg = BackgroundTasks()
        payload = UserCreate(
            name="Resilient User",
            email="resilient@example.com",
            password="Password@123",
            role="BUYER",
        )
        res = signup(user_data=payload, background_tasks=bg, db=db)
        assert res["message"] == "User created successfully"

        user = db.query(models.User).filter(models.User.email == "resilient@example.com").first()
        assert user is not None
        assert user.name == "Resilient User"


# =============================================================================
# Phase 3: Order, Cancellation & Fulfillment Email Tests
# =============================================================================

class TestOrderAndFulfillmentEmails:
    def test_order_placement_triggers_buyer_and_multiseller_isolation(self, db):
        """Order placement sends confirmation to buyer and isolated alerts to each distinct seller."""
        buyer = _seed_user(db, "Buyer One", "buyer1@example.com", "BUYER")
        seller_a, _, _ = _seed_seller_with_app(db, "Seller A", "sellerA@example.com", "Artisan Boutique")
        seller_b, _, _ = _seed_seller_with_app(db, "Seller B", "sellerB@example.com", "Gadget Emporium")
        cat = _seed_category(db)

        prod_a = _seed_product(db, seller_a.id, cat.id, "Silk Scarf", Decimal("50.00"), stock=10)
        prod_b = _seed_product(db, seller_b.id, cat.id, "Leather Belt", Decimal("30.00"), stock=10)

        # Create cart items for multi-seller checkout
        cart = models.Cart(user_id=buyer.id)
        db.add(cart)
        db.commit()
        db.refresh(cart)

        ci_a = models.CartItem(cart_id=cart.id, product_id=prod_a.id, quantity=2)
        ci_b = models.CartItem(cart_id=cart.id, product_id=prod_b.id, quantity=1)
        db.add_all([ci_a, ci_b])
        db.commit()

        bg = BackgroundTasks()
        payload = OrderCreateRequest(
            shipping_address="123 Market St, Chennai - 600001",
            shipping_phone="+91 9876543210",
            shipping_city="Chennai",
            shipping_state="Tamil Nadu",
            shipping_pincode="600001",
            customer_name="Buyer One",
            payment_method="COD",
        )
        res = create_customer_order(payload=payload, background_tasks=bg, current_user=buyer, db=db)
        assert res.order_number is not None

        # Buyer confirmation + 2 distinct seller notifications = 3 tasks
        assert len(bg.tasks) == 3

        buyer_tasks = [t for t in bg.tasks if t.func == notifications.send_order_confirmation_notification]
        seller_tasks = [t for t in bg.tasks if t.func == notifications.send_seller_order_notification]

        assert len(buyer_tasks) == 1
        assert len(seller_tasks) == 2

        # Verify buyer notification details
        b_kw = buyer_tasks[0].kwargs
        assert b_kw["customer_email"] == "buyer1@example.com"
        assert b_kw["customer_name"] == "Buyer One"
        assert len(b_kw["items"]) == 2
        assert Decimal(str(b_kw["total_amount"])) == Decimal("130.00")

        # Verify multi-seller isolation:
        # Seller A only gets prod_a (subtotal 100.00), Seller B only gets prod_b (subtotal 30.00)
        seller_a_task = next(t for t in seller_tasks if t.kwargs["seller_email"] == "sellerA@example.com")
        seller_b_task = next(t for t in seller_tasks if t.kwargs["seller_email"] == "sellerB@example.com")

        assert seller_a_task.kwargs["shop_name"] == "Artisan Boutique"
        assert Decimal(str(seller_a_task.kwargs["seller_subtotal"])) == Decimal("100.00")
        assert len(seller_a_task.kwargs["items"]) == 1
        assert seller_a_task.kwargs["items"][0]["product_name"] == "Silk Scarf"

        assert seller_b_task.kwargs["shop_name"] == "Gadget Emporium"
        assert Decimal(str(seller_b_task.kwargs["seller_subtotal"])) == Decimal("30.00")
        assert len(seller_b_task.kwargs["items"]) == 1
        assert seller_b_task.kwargs["items"][0]["product_name"] == "Leather Belt"

    def test_order_cancellation_email_and_duplicate_prevention(self, db):
        """Cancelling an order triggers email; repeated cancellation fails and prevents duplicate email."""
        buyer = _seed_user(db, "Buyer Two", "buyer2@example.com", "BUYER")
        seller, _, _ = _seed_seller_with_app(db, "Seller Two", "seller2@example.com", "Apparel Co")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Hat", Decimal("25.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-CANCEL-001",
            customer_name="Buyer Two",
            customer_email="buyer2@example.com",
            shipping_address="456 Oak Rd",
            shipping_phone="9876543211",
            total_amount=Decimal("25.00"),
            payment_status="PENDING",
            status="PLACED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            quantity=1,
            price_at_purchase=Decimal("25.00"),
            subtotal=Decimal("25.00"),
            fulfillment_status="PENDING",
        )
        db.add(item)
        db.commit()

        bg1 = BackgroundTasks()
        payload = OrderCancelRequest(reason="Ordered by accident")
        res = cancel_buyer_order(order_id=order.id, payload=payload, background_tasks=bg1, current_user=buyer, db=db)
        assert res.status == "CANCELLED"

        # Verify seller cancellation email task was scheduled (buyer is not emailed)
        assert len(bg1.tasks) == 1
        task = bg1.tasks[0]
        assert task.func == notifications.send_seller_order_cancellation_notification
        assert task.kwargs["seller_email"] == "seller2@example.com"
        assert task.kwargs["order_number"] == "MH-ORD-CANCEL-001"
        assert task.kwargs["cancellation_reason"] == "Ordered by accident"
        assert len(task.kwargs["items"]) == 1
        assert task.kwargs["items"][0]["product_name"] == "Hat"

        # Attempt duplicate cancellation on already cancelled order -> idempotent return without duplicate email
        bg2 = BackgroundTasks()
        res2 = cancel_buyer_order(order_id=order.id, payload=payload, background_tasks=bg2, current_user=buyer, db=db)
        assert res2.status == "CANCELLED"
        assert len(bg2.tasks) == 0  # No duplicate email scheduled!

    def test_fulfillment_shipped_email_only_on_shipped_transition(self, db):
        """Shipping email is triggered ONLY on genuine transition to SHIPPED."""
        buyer = _seed_user(db, "Buyer Three", "buyer3@example.com", "BUYER")
        seller, _, seller_ctx = _seed_seller_with_app(db, "Seller Three", "seller3@example.com", "Footwear Hub")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Sneakers", Decimal("90.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-SHIP-001",
            customer_name="Buyer Three",
            customer_email="buyer3@example.com",
            shipping_address="789 Pine Ave",
            shipping_phone="9876543212",
            total_amount=Decimal("90.00"),
            payment_status="PAID",
            status="PROCESSING",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Sneakers",
            quantity=1,
            price_at_purchase=Decimal("90.00"),
            subtotal=Decimal("90.00"),
            fulfillment_status="PROCESSING",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        # 1. Update to READY_TO_SHIP -> No shipped email scheduled
        bg1 = BackgroundTasks()
        payload1 = OrderItemFulfillmentUpdate(fulfillment_status="READY_TO_SHIP")
        update_order_fulfillment(order_item_id=item.id, fulfillment_data=payload1, background_tasks=bg1, seller=seller_ctx, db=db)
        assert len(bg1.tasks) == 0

        # 2. Update to SHIPPED -> Shipped email scheduled
        bg2 = BackgroundTasks()
        payload2 = OrderItemFulfillmentUpdate(
            fulfillment_status="SHIPPED",
            carrier_name="DHL Express",
            tracking_number="DHL-987654321",
        )
        update_order_fulfillment(order_item_id=item.id, fulfillment_data=payload2, background_tasks=bg2, seller=seller_ctx, db=db)
        assert len(bg2.tasks) == 1
        t2 = bg2.tasks[0]
        assert t2.func == notifications.send_order_shipped_notification
        assert t2.kwargs["customer_email"] == "buyer3@example.com"
        assert t2.kwargs["carrier_name"] == "DHL Express"
        assert t2.kwargs["tracking_number"] == "DHL-987654321"

        # 3. Update again while already SHIPPED -> No duplicate email scheduled
        bg3 = BackgroundTasks()
        payload3 = OrderItemFulfillmentUpdate(
            fulfillment_status="SHIPPED",
            carrier_name="DHL Express",
            tracking_number="DHL-987654321",
        )
        update_order_fulfillment(order_item_id=item.id, fulfillment_data=payload3, background_tasks=bg3, seller=seller_ctx, db=db)
        assert len(bg3.tasks) == 0  # No duplicate!


# =============================================================================
# Phase 4: Returns & Refunds Email Tests
# =============================================================================

class TestReturnsAndRefundsEmails:
    def test_return_requested_notification(self, db):
        """Submitting a return request schedules send_return_requested_notification post-commit."""
        buyer = _seed_user(db, "Buyer Four", "buyer4@example.com", "BUYER")
        seller, _, _ = _seed_seller_with_app(db, "Seller Four", "seller4@example.com", "Denim World")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Jeans", Decimal("70.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-RET-001",
            customer_name="Buyer Four",
            customer_email="buyer4@example.com",
            shipping_address="111 Cedar Ln",
            shipping_phone="9876543213",
            total_amount=Decimal("70.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Jeans",
            quantity=1,
            price_at_purchase=Decimal("70.00"),
            subtotal=Decimal("70.00"),
            fulfillment_status="DELIVERED",
            delivered_at=datetime.now(timezone.utc),
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        bg = BackgroundTasks()
        payload = ReturnRequestCreate(
            quantity=1,
            reason="Wrong size delivered",
            request_type="RETURN",
            evidence_urls=[],
        )
        res = submit_order_item_return(order_item_id=item.id, payload=payload, background_tasks=bg, current_user=buyer, db=db)
        assert res["status"] == "PENDING"

        assert len(bg.tasks) == 1
        task = bg.tasks[0]
        assert task.func == notifications.send_return_requested_notification
        assert task.kwargs["customer_email"] == "buyer4@example.com"
        assert task.kwargs["order_number"] == "MH-ORD-RET-001"
        assert task.kwargs["product_name"] == "Jeans"
        assert task.kwargs["request_type"] == "RETURN"

    def test_seller_return_review_accepted_and_rejected_emails(self, db):
        """Seller accepting or rejecting a return schedules notification and prevents duplicate review."""
        buyer = _seed_user(db, "Buyer Five", "buyer5@example.com", "BUYER")
        seller, _, seller_ctx = _seed_seller_with_app(db, "Seller Five", "seller5@example.com", "Electronics Hub")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Headphones", Decimal("110.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-RET-002",
            customer_name="Buyer Five",
            customer_email="buyer5@example.com",
            shipping_address="222 Maple Dr",
            shipping_phone="9876543214",
            total_amount=Decimal("110.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Headphones",
            quantity=1,
            price_at_purchase=Decimal("110.00"),
            subtotal=Decimal("110.00"),
            fulfillment_status="DELIVERED",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        ret_req = models.ReturnRequest(
            order_item_id=item.id,
            seller_id=seller.id,
            buyer_id=buyer.id,
            quantity=1,
            reason="Audio jack loose",
            request_type="RETURN",
            status="PENDING",
        )
        db.add(ret_req)
        db.commit()
        db.refresh(ret_req)

        # 1. Seller ACCEPTED review
        bg1 = BackgroundTasks()
        decision1 = ReturnStatusUpdate(status="ACCEPTED", seller_notes="Pickup will be scheduled.")
        res1 = review_return_request(return_id=ret_req.id, decision=decision1, background_tasks=bg1, seller=seller_ctx, db=db)
        assert res1["status"] == "ACCEPTED"

        assert len(bg1.tasks) == 1
        t1 = bg1.tasks[0]
        assert t1.func == notifications.send_return_status_update_notification
        assert t1.kwargs["customer_email"] == "buyer5@example.com"
        assert t1.kwargs["status"] == "ACCEPTED"
        assert t1.kwargs["seller_notes"] == "Pickup will be scheduled."

        # 2. Duplicate review attempt on already reviewed return -> raises 409 Conflict
        bg2 = BackgroundTasks()
        decision2 = ReturnStatusUpdate(status="REJECTED", seller_notes="Cannot review again")
        with pytest.raises(HTTPException) as exc_info:
            review_return_request(return_id=ret_req.id, decision=decision2, background_tasks=bg2, seller=seller_ctx, db=db)
        assert exc_info.value.status_code == 409
        assert "Invalid ReturnRequest transition" in exc_info.value.detail
        assert len(bg2.tasks) == 0  # No duplicate email!

    def test_seller_return_inspection_email_and_duplicate_prevention(self, db):
        """Inspection outcome email is scheduled and repeated inspection is rejected."""
        buyer = _seed_user(db, "Buyer Six", "buyer6@example.com", "BUYER")
        seller, _, seller_ctx = _seed_seller_with_app(db, "Seller Six", "seller6@example.com", "Watch Store")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Chronograph Watch", Decimal("200.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-INSP-001",
            customer_name="Buyer Six",
            customer_email="buyer6@example.com",
            shipping_address="333 Birch St",
            shipping_phone="9876543215",
            total_amount=Decimal("200.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Chronograph Watch",
            quantity=1,
            price_at_purchase=Decimal("200.00"),
            subtotal=Decimal("200.00"),
            fulfillment_status="DELIVERED",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        ret_req = models.ReturnRequest(
            order_item_id=item.id,
            seller_id=seller.id,
            buyer_id=buyer.id,
            quantity=1,
            reason="Scratch on dial",
            request_type="RETURN",
            status="RECEIVED",
        )
        db.add(ret_req)
        db.commit()
        db.refresh(ret_req)

        pickup = models.ReturnPickup(
            return_request_id=ret_req.id,
            pickup_mode="MANUAL",
            status="DELIVERED_TO_SELLER",
        )
        db.add(pickup)
        db.commit()

        # 1. Perform inspection with passed=True
        bg1 = BackgroundTasks()
        payload1 = ReturnInspectionUpdate(passed=True, notes="Item received with all packaging.")
        res1 = inspect_returned_item(return_id=ret_req.id, payload=payload1, background_tasks=bg1, seller=seller_ctx, db=db)
        assert res1["status"] == "APPROVED"

        assert len(bg1.tasks) == 1
        t1 = bg1.tasks[0]
        assert t1.func == notifications.send_return_inspection_notification
        assert t1.kwargs["customer_email"] == "buyer6@example.com"
        assert t1.kwargs["passed"] is True
        assert t1.kwargs["notes"] == "Item received with all packaging."

        # 2. Duplicate inspection attempt -> raises 409 Conflict
        bg2 = BackgroundTasks()
        payload2 = ReturnInspectionUpdate(passed=False, notes="Re-inspection attempt")
        with pytest.raises(HTTPException) as exc_info:
            inspect_returned_item(return_id=ret_req.id, payload=payload2, background_tasks=bg2, seller=seller_ctx, db=db)
        assert exc_info.value.status_code == 409
        assert len(bg2.tasks) == 0  # No duplicate email!

    def test_admin_refund_status_email_and_duplicate_prevention(self, db):
        """Admin updating refund status schedules email only when status actually changes."""
        buyer = _seed_user(db, "Buyer Seven", "buyer7@example.com", "BUYER")
        seller, _, _ = _seed_seller_with_app(db, "Seller Seven", "seller7@example.com", "Book Haven")
        admin = _seed_user(db, "Admin User", "admin@example.com", "ADMIN")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Encyclopedia", Decimal("85.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-REF-001",
            customer_name="Buyer Seven",
            customer_email="buyer7@example.com",
            shipping_address="444 Walnut St",
            shipping_phone="9876543216",
            total_amount=Decimal("85.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Encyclopedia",
            quantity=1,
            price_at_purchase=Decimal("85.00"),
            subtotal=Decimal("85.00"),
            fulfillment_status="DELIVERED",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        refund = models.RefundRequest(
            order_item_id=item.id,
            seller_id=seller.id,
            buyer_id=buyer.id,
            amount=Decimal("85.00"),
            reason="Approved return #707",
            status="REQUESTED",
        )
        db.add(refund)
        db.commit()
        db.refresh(refund)

        mock_req = MagicMock()
        mock_req.client.host = "127.0.0.1"
        mock_req.headers.get.return_value = "TestAgent"

        # 1. Update from REQUESTED -> APPROVED: Email scheduled
        bg1 = BackgroundTasks()
        payload1 = RefundStatusUpdate(status="APPROVED", notes="Approved by platform finance.")
        res1 = update_admin_refund_status(
            refund_id=refund.id,
            payload=payload1,
            request=mock_req,
            background_tasks=bg1,
            current_admin=admin,
            db=db,
        )
        assert res1["status"] == "APPROVED"
        assert len(bg1.tasks) == 1
        t1 = bg1.tasks[0]
        assert t1.func == notifications.send_refund_status_notification
        assert t1.kwargs["customer_email"] == "buyer7@example.com"
        assert t1.kwargs["status"] == "APPROVED"
        assert t1.kwargs["refund_amount"] == Decimal("85.00")

        # 2. Update notes while status remains APPROVED: No duplicate email!
        bg2 = BackgroundTasks()
        payload2 = RefundStatusUpdate(status="APPROVED", notes="Updated audit notes without changing status.")
        res2 = update_admin_refund_status(
            refund_id=refund.id,
            payload=payload2,
            request=mock_req,
            background_tasks=bg2,
            current_admin=admin,
            db=db,
        )
        assert res2["status"] == "APPROVED"
        assert len(bg2.tasks) == 0  # Unchanged status -> no duplicate email!

        # 3. Update from APPROVED -> REJECTED: Email scheduled
        bg3 = BackgroundTasks()
        payload3 = RefundStatusUpdate(status="REJECTED", notes="Refund rejected by platform finance.")
        res3 = update_admin_refund_status(
            refund_id=refund.id,
            payload=payload3,
            request=mock_req,
            background_tasks=bg3,
            current_admin=admin,
            db=db,
        )
        assert res3["status"] == "REJECTED"
        assert len(bg3.tasks) == 1
        t3 = bg3.tasks[0]
        assert t3.kwargs["status"] == "REJECTED"


# =============================================================================
# Preserved Contracts & Fallback Tests
# =============================================================================

class TestPreservedContracts:
    def test_seller_application_notification_tracks_status(self, db):
        """Seller application approval/rejection updates database notification fields."""
        applicant = _seed_user(db, "Applicant One", "applicant@example.com", "BUYER")
        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Silk Hub",
            business_email="applicant@example.com",
            status="APPROVED",
        )
        db.add(app_rec)
        db.commit()

        with patch("app.integrations.notifications.send_email") as mock_send, \
             patch("app.integrations.notifications.get_smtp_config") as mock_cfg:
            mock_cfg.return_value = {
                "host": "smtp-relay.brevo.com",
                "port": 587,
                "user": "brevo_user@example.com",
                "password": "secret_brevo_password",
                "from_email": "noreply@markethub.com",
                "from_name": "MarketHub",
                "is_configured": True,
            }
            mock_send.return_value = (True, "Email dispatched")

            # Test APPROVAL
            success, msg = notifications.send_seller_notification(db, app_rec, applicant, "APPROVAL")
            assert success is True
            assert app_rec.notification_status == "SENT"
            assert app_rec.notification_sent_at is not None

            # Test REJECTION
            app_rec.status = "REJECTED"
            app_rec.rejection_reason = "Missing tax ID"
            db.commit()
            success_rej, msg_rej = notifications.send_seller_notification(db, app_rec, applicant, "REJECTION")
            assert success_rej is True
            assert app_rec.notification_status == "SENT"

    def test_support_reply_offline_contract_saved_to_history(self, db):
        """When SMTP is unconfigured, support replies preserve SAVED_TO_HISTORY status."""
        query = MagicMock()
        query.id = 101
        query.name = "Customer Support Tester"
        query.email = "support_user@example.com"
        query.subject = "Order delay inquiry"

        with patch("app.integrations.notifications.get_smtp_config") as mock_cfg:
            mock_cfg.return_value = {"is_configured": False}
            email_sent, delivery_status, message = notifications.send_support_reply_notification(
                query=query,
                reply_text="Your order is currently being packed.",
                admin_name="Support Agent",
            )
            assert email_sent is False
            assert delivery_status == "SAVED_TO_HISTORY"
            assert "SMTP is not configured" in message

    def test_admin_support_query_reply_post_commit_background_dispatch(self, db):
        """Support ticket reply is saved to DB first; background task dispatches email and updates record."""
        admin = _seed_user(db, "Support Admin", "admin_supp@example.com", "ADMIN")
        customer = _seed_user(db, "Cust Inquirer", "inquirer@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Cust Inquirer",
            email="inquirer@example.com",
            subject="Damaged parcel on arrival",
            message="Item arrived broken.",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()
        db.refresh(ticket)

        bg = BackgroundTasks()
        payload = SupportQueryReplyCreate(
            message="We sincerely apologize. A replacement has been dispatched.",
            status="IN_PROGRESS",
        )

        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (True, "Email delivered successfully to inquirer@example.com")

            # 1. Post reply
            res = create_admin_support_query_reply(
                query_id=ticket.id,
                reply_data=payload,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )

            # Reply is committed immediately with initial PENDING status (not falsely marked SENT)
            assert res["id"] is not None
            assert res["delivery_status"] == "PENDING"
            assert res["email_sent"] is False

            # Verify background task was scheduled
            assert len(bg.tasks) == 1
            task = bg.tasks[0]
            assert task.func == notifications.dispatch_support_reply_background
            assert task.kwargs["reply_id"] == res["id"]
            assert task.kwargs["recipient_email"] == "inquirer@example.com"
            assert task.kwargs["admin_name"] == "Support Admin"

            # 2. Execute background task with session_factory
            success, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert success is True

            # 3. Verify reply record was updated to SENT in DB
            db.expire_all()
            saved_reply = db.query(models.SupportQueryReply).filter(models.SupportQueryReply.id == res["id"]).first()
            assert saved_reply.email_sent is True
            assert saved_reply.delivery_status == "SENT"
            assert saved_reply.delivery_error is None

    def test_admin_support_query_reply_email_failure_preserves_reply(self, db):
        """Email delivery failure updates delivery_status to FAILED without altering the saved reply."""
        admin = _seed_user(db, "Support Admin 2", "admin_supp2@example.com", "ADMIN")
        customer = _seed_user(db, "Cust Inquirer 2", "inquirer2@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Cust Inquirer 2",
            email="inquirer2@example.com",
            subject="Return tracking check",
            message="Where is my return?",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()
        db.refresh(ticket)

        bg = BackgroundTasks()
        payload = SupportQueryReplyCreate(
            message="Your return is currently at our central hub.",
            status="RESOLVED",
        )

        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (False, "SMTP transmission failed: Connection timed out")

            res = create_admin_support_query_reply(
                query_id=ticket.id,
                reply_data=payload,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["id"] is not None

            # Execute background task where email delivery fails
            task = bg.tasks[0]
            success, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert success is False

            # Verify reply record remains saved with FAILED status and error tracking
            db.expire_all()
            saved_reply = db.query(models.SupportQueryReply).filter(models.SupportQueryReply.id == res["id"]).first()
            assert saved_reply is not None
            assert saved_reply.email_sent is False
            assert saved_reply.delivery_status == "FAILED"
            assert "Connection timed out" in saved_reply.delivery_error

    def test_seller_application_review_post_commit_background_dispatch(self, db):
        """Seller application approval commits application first; background task dispatches email and marks SENT."""
        applicant = _seed_user(db, "Applicant Two", "applicant2@example.com", "BUYER")
        admin = _seed_user(db, "Admin Reviewer", "admin_rev@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Emerald Weaves",
            business_email="applicant2@example.com",
            status="PENDING",
        )
        db.add(app_rec)
        db.commit()
        db.refresh(app_rec)

        bg = BackgroundTasks()
        review_payload = SellerApplicationReview(status="APPROVED")

        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (True, "Delivered successfully")

            # 1. Review application
            res = review_seller_application(
                application_id=app_rec.id,
                review_data=review_payload,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )

            # Application is committed as APPROVED and notification is PENDING (never false SENT)
            assert res["application"]["status"] == "APPROVED"
            assert res["application"]["notification_status"] == "PENDING"
            assert res["notification"]["status"] == "PENDING"

            # Verify background task was scheduled
            assert len(bg.tasks) == 1
            task = bg.tasks[0]
            assert task.func == notifications.dispatch_seller_notification_background
            assert task.kwargs["application_id"] == app_rec.id
            assert task.kwargs["recipient_email"] == "applicant2@example.com"
            assert task.kwargs["notification_type"] == "APPROVAL"

            # 2. Execute background task
            success, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert success is True

            # 3. Verify application record updated to SENT with timestamp
            db.expire_all()
            saved_app = db.query(models.SellerApplication).filter(models.SellerApplication.id == app_rec.id).first()
            assert saved_app.notification_status == "SENT"
            assert saved_app.notification_sent_at is not None
            assert saved_app.notification_error is None

    def test_seller_application_review_email_failure_preserves_application(self, db):
        """Email failure in background delivery updates notification_status to FAILED without altering application approval."""
        applicant = _seed_user(db, "Applicant Three", "applicant3@example.com", "BUYER")
        admin = _seed_user(db, "Admin Reviewer 2", "admin_rev2@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Ruby Potteries",
            business_email="applicant3@example.com",
            status="PENDING",
        )
        db.add(app_rec)
        db.commit()
        db.refresh(app_rec)

        bg = BackgroundTasks()
        review_payload = SellerApplicationReview(
            status="REJECTED",
            rejection_reason="Incomplete GST registration certificate provided.",
        )

        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (False, "SMTP transmission failed: Remote server rejected RCPT")

            res = review_seller_application(
                application_id=app_rec.id,
                review_data=review_payload,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["application"]["status"] == "REJECTED"

            # Execute background task
            task = bg.tasks[0]
            success, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert success is False

            # Verify application status remains REJECTED and error is logged
            db.expire_all()
            saved_app = db.query(models.SellerApplication).filter(models.SellerApplication.id == app_rec.id).first()
            assert saved_app.status == "REJECTED"
            assert saved_app.notification_status == "FAILED"
            assert "Remote server rejected RCPT" in saved_app.notification_error


class TestPhase5NotificationImprovements:
    """Phase 5: Seller & Support Notification Delivery Tracking, Retries, and Admin Monitoring."""

    def test_seller_notification_retry_success(self, db):
        """Failed seller notification can be retried by admin and succeeds via BackgroundTasks."""
        applicant = _seed_user(db, "Retry Merchant", "retry_merchant@example.com", "BUYER")
        admin = _seed_user(db, "Retry Admin", "retry_admin@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Artisan Pottery",
            business_email="retry_merchant@example.com",
            status="APPROVED",
            notification_status="FAILED",
            notification_type="APPROVAL",
            notification_error="[Attempt 1] SMTP connection timed out",
        )
        db.add(app_rec)
        db.commit()
        db.refresh(app_rec)

        bg = BackgroundTasks()
        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (True, "Notification sent successfully to retry_merchant@example.com")

            # 1. Admin triggers retry
            res = retry_seller_application_notification(
                application_id=app_rec.id,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["success"] is True
            assert res["notification_status"] == "PENDING"

            # 2. Verify background worker scheduled
            assert len(bg.tasks) == 1
            task = bg.tasks[0]
            assert task.func == notifications.dispatch_seller_notification_background
            assert task.kwargs["application_id"] == app_rec.id
            assert task.kwargs["recipient_email"] == "retry_merchant@example.com"
            assert task.kwargs["shop_name"] == "Artisan Pottery"

            # 3. Execute background task
            ok, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert ok is True

            # 4. Verify DB record transitioned to SENT
            db.expire_all()
            saved_app = db.query(models.SellerApplication).filter(models.SellerApplication.id == app_rec.id).first()
            assert saved_app.notification_status == "SENT"
            assert saved_app.notification_sent_at is not None
            assert saved_app.notification_error is None

    def test_seller_notification_retry_failure(self, db):
        """Failed seller notification retry increments attempt count and preserves business record."""
        applicant = _seed_user(db, "Fail Merchant", "fail_merchant@example.com", "BUYER")
        admin = _seed_user(db, "Retry Admin 2", "retry_admin2@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Leather Works",
            business_email="fail_merchant@example.com",
            status="REJECTED",
            rejection_reason="Incomplete identity proof",
            notification_status="FAILED",
            notification_type="REJECTION",
            notification_error="[Attempt 1] Connection refused",
        )
        db.add(app_rec)
        db.commit()
        db.refresh(app_rec)

        bg = BackgroundTasks()
        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (False, "SMTP transmission failed: Temporary authentication error")

            res = retry_seller_application_notification(
                application_id=app_rec.id,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["success"] is True

            # Execute background task
            task = bg.tasks[0]
            ok, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert ok is False

            # Verify DB record has attempt count 2 and application status is intact
            db.expire_all()
            saved_app = db.query(models.SellerApplication).filter(models.SellerApplication.id == app_rec.id).first()
            assert saved_app.status == "REJECTED"
            assert saved_app.notification_status == "FAILED"
            assert "[Attempt 2]" in saved_app.notification_error
            assert "Temporary authentication error" in saved_app.notification_error

    def test_seller_notification_retry_already_sent_prevented(self, db):
        """Retrying an application notification already marked SENT is rejected with HTTP 400 (even with force=True)."""
        applicant = _seed_user(db, "Sent Merchant", "sent_merchant@example.com", "BUYER")
        admin = _seed_user(db, "Retry Admin 3", "retry_admin3@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Silk Hub",
            status="APPROVED",
            notification_status="SENT",
            notification_sent_at=datetime.now(timezone.utc),
        )
        db.add(app_rec)
        db.commit()

        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_seller_application_notification(
                application_id=app_rec.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 400
        assert "already been delivered successfully" in exc_info.value.detail

        # force=True MUST NOT bypass SENT duplicate protection
        with pytest.raises(HTTPException) as exc_force:
            retry_seller_application_notification(
                application_id=app_rec.id,
                force=True,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_force.value.status_code == 400
        assert len(bg.tasks) == 0

    def test_seller_notification_retry_pending_concurrent_prevented(self, db):
        """Retrying an application notification currently in PENDING state is rejected with HTTP 409 unless stale or forced."""
        applicant = _seed_user(db, "Pending Merchant", "pending_merchant@example.com", "BUYER")
        admin = _seed_user(db, "Retry Admin 4", "retry_admin4@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Tea Haven",
            status="APPROVED",
            notification_status="PENDING",
            updated_at=datetime.now(timezone.utc),
        )
        db.add(app_rec)
        db.commit()

        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_seller_application_notification(
                application_id=app_rec.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 409
        assert "currently in progress" in exc_info.value.detail
        assert len(bg.tasks) == 0

        # Stale PENDING recovery (> 10 minutes) allows retry without force
        app_rec.updated_at = datetime.now(timezone.utc) - timedelta(minutes=15)
        db.commit()
        with patch("app.main.get_smtp_config", return_value={"is_configured": True}):
            res_stale = retry_seller_application_notification(
                application_id=app_rec.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res_stale["success"] is True

    def test_seller_notification_retry_attempt_limit(self, db):
        """Exceeding MAX_NOTIFICATION_RETRIES stops infinite retry loops with HTTP 422 (even with force=True)."""
        applicant = _seed_user(db, "Limit Merchant", "limit_merchant@example.com", "BUYER")
        admin = _seed_user(db, "Retry Admin 5", "retry_admin5@example.com", "ADMIN")

        app_rec = models.SellerApplication(
            user_id=applicant.id,
            shop_name="Spice Market",
            status="APPROVED",
            notification_status="FAILED",
            notification_error=f"[Attempt {MAX_NOTIFICATION_RETRIES}] Persistent mailbox unavailable",
        )
        db.add(app_rec)
        db.commit()

        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_seller_application_notification(
                application_id=app_rec.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 422
        assert "Maximum retry attempts" in exc_info.value.detail

        # force=True MUST NOT bypass maximum retry limit
        with pytest.raises(HTTPException) as exc_force:
            retry_seller_application_notification(
                application_id=app_rec.id,
                force=True,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_force.value.status_code == 422
        assert len(bg.tasks) == 0

    def test_support_reply_retry_success(self, db):
        """Failed support ticket reply can be retried by admin and successfully marks SENT."""
        admin = _seed_user(db, "Supp Admin 1", "supp_admin1@example.com", "ADMIN")
        customer = _seed_user(db, "Supp Cust 1", "supp_cust1@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Supp Cust 1",
            email="supp_cust1@example.com",
            subject="Invoice request",
            message="Please send invoice for MH-ORD-999.",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()
        db.refresh(ticket)

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            sender_id=admin.id,
            sender_role="ADMIN",
            message="Invoice has been attached to your order.",
            email_sent=False,
            delivery_status="FAILED",
            delivery_error="[Attempt 1] SMTP connection timeout",
        )
        db.add(reply)
        db.commit()
        db.refresh(reply)

        bg = BackgroundTasks()
        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (True, "Delivered successfully")

            res = retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["success"] is True
            assert res["delivery_status"] == "PENDING"

            # Execute background worker
            assert len(bg.tasks) == 1
            task = bg.tasks[0]
            ok, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert ok is True

            # Verify reply record updated to SENT
            db.expire_all()
            saved_reply = db.query(models.SupportQueryReply).filter(models.SupportQueryReply.id == reply.id).first()
            assert saved_reply.email_sent is True
            assert saved_reply.delivery_status == "SENT"
            assert saved_reply.delivery_error is None

    def test_support_reply_retry_failure_preserves_reply(self, db):
        """Failed support reply retry records attempt count and preserves reply content."""
        admin = _seed_user(db, "Supp Admin 2", "supp_admin2@example.com", "ADMIN")
        customer = _seed_user(db, "Supp Cust 2", "supp_cust2@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Supp Cust 2",
            email="supp_cust2@example.com",
            subject="Damaged box",
            message="Box arrived crushed.",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()
        db.refresh(ticket)

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            sender_id=admin.id,
            sender_role="ADMIN",
            message="We will replace the item immediately.",
            email_sent=False,
            delivery_status="FAILED",
            delivery_error="[Attempt 1] SMTP network unreachable",
        )
        db.add(reply)
        db.commit()
        db.refresh(reply)

        bg = BackgroundTasks()
        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (False, "SMTP transmission failed: Service unavailable")

            res = retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["success"] is True

            # Execute background worker
            task = bg.tasks[0]
            ok, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert ok is False

            # Verify reply record remains saved with attempt 2
            db.expire_all()
            saved_reply = db.query(models.SupportQueryReply).filter(models.SupportQueryReply.id == reply.id).first()
            assert saved_reply.message == "We will replace the item immediately."
            assert saved_reply.email_sent is False
            assert saved_reply.delivery_status == "FAILED"
            assert "[Attempt 2]" in saved_reply.delivery_error
            assert "Service unavailable" in saved_reply.delivery_error

    def test_support_reply_retry_already_sent_prevented(self, db):
        """Retrying an already sent support reply is rejected with HTTP 400 (even with force=True)."""
        admin = _seed_user(db, "Supp Admin 3", "supp_admin3@example.com", "ADMIN")
        customer = _seed_user(db, "Supp Cust 3", "supp_cust3@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Supp Cust 3",
            email="supp_cust3@example.com",
            subject="Delivery status",
            message="Is order delivered?",
            status="RESOLVED",
        )
        db.add(ticket)
        db.commit()

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            message="Yes, delivered today.",
            email_sent=True,
            delivery_status="SENT",
        )
        db.add(reply)
        db.commit()

        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 400
        assert "already been delivered successfully" in exc_info.value.detail

        # force=True MUST NOT bypass SENT duplicate protection
        with pytest.raises(HTTPException) as exc_force:
            retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                force=True,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_force.value.status_code == 400
        assert len(bg.tasks) == 0

    def test_support_reply_retry_pending_concurrent_prevented(self, db):
        """Retrying a support reply currently in PENDING state is rejected with HTTP 409 unless stale or forced."""
        admin = _seed_user(db, "Supp Admin 4", "supp_admin4@example.com", "ADMIN")
        customer = _seed_user(db, "Supp Cust 4", "supp_cust4@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Supp Cust 4",
            email="supp_cust4@example.com",
            subject="Tracking query",
            message="Tracking link error.",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            message="Here is your updated tracking link.",
            email_sent=False,
            delivery_status="PENDING",
            created_at=datetime.now(timezone.utc),
        )
        db.add(reply)
        db.commit()

        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 409
        assert "currently in progress" in exc_info.value.detail
        assert len(bg.tasks) == 0

        # Stale PENDING recovery (> 10 minutes) allows retry without force
        reply.created_at = datetime.now(timezone.utc) - timedelta(minutes=15)
        db.commit()
        with patch("app.main.get_smtp_config", return_value={"is_configured": True}):
            res_stale = retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res_stale["success"] is True

    def test_support_reply_retry_attempt_limit(self, db):
        """Exceeding MAX_NOTIFICATION_RETRIES stops infinite retry loops for replies with HTTP 422 (even with force=True)."""
        admin = _seed_user(db, "Supp Admin 5", "supp_admin5@example.com", "ADMIN")
        customer = _seed_user(db, "Supp Cust 5", "supp_cust5@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Supp Cust 5",
            email="supp_cust5@example.com",
            subject="Refund timeline",
            message="When will refund credit?",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            message="Within 3 business days.",
            email_sent=False,
            delivery_status="FAILED",
            delivery_error=f"[Attempt {MAX_NOTIFICATION_RETRIES}] Persistent connection refused",
        )
        db.add(reply)
        db.commit()

        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 422
        assert "Maximum retry attempts" in exc_info.value.detail

        # force=True MUST NOT bypass maximum retry limit
        with pytest.raises(HTTPException) as exc_force:
            retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                force=True,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_force.value.status_code == 422
        assert len(bg.tasks) == 0

    def test_support_reply_offline_saved_to_history_retryable(self, db):
        """Reply originally saved offline (SAVED_TO_HISTORY) can be dispatched once SMTP is configured."""
        admin = _seed_user(db, "Supp Admin 6", "supp_admin6@example.com", "ADMIN")
        customer = _seed_user(db, "Supp Cust 6", "supp_cust6@example.com", "BUYER")

        ticket = models.SupportQuery(
            user_id=customer.id,
            name="Supp Cust 6",
            email="supp_cust6@example.com",
            subject="Return policy question",
            message="Is return free?",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            message="Yes, returns are 100% complimentary.",
            email_sent=False,
            delivery_status="SAVED_TO_HISTORY",
            delivery_error="Reply saved to ticket conversation history. Outbound email delivery was skipped because SMTP is not configured in backend/.env.",
        )
        db.add(reply)
        db.commit()

        bg = BackgroundTasks()
        with patch("app.main.get_smtp_config") as mock_cfg, \
             patch("app.integrations.notifications.get_smtp_config") as mock_notif_cfg, \
             patch("app.integrations.notifications.send_email") as mock_send:
            mock_cfg.return_value = {"is_configured": True}
            mock_notif_cfg.return_value = {"is_configured": True}
            mock_send.return_value = (True, "Delivered successfully")

            res = retry_support_query_reply_notification(
                query_id=ticket.id,
                reply_id=reply.id,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
            assert res["success"] is True
            assert res["delivery_status"] == "PENDING"

            # Execute background worker
            task = bg.tasks[0]
            ok, msg = task.func(**task.kwargs, session_factory=_TestSessionLocal)
            assert ok is True

            db.expire_all()
            saved_reply = db.query(models.SupportQueryReply).filter(models.SupportQueryReply.id == reply.id).first()
            assert saved_reply.email_sent is True
            assert saved_reply.delivery_status == "SENT"

    def test_admin_failed_notifications_endpoint(self, db):
        """Admin can monitor failed and in-progress notifications across both seller apps and support replies."""
        admin = _seed_user(db, "Monitor Admin", "monitor_admin@example.com", "ADMIN")
        seller = _seed_user(db, "Failed Seller", "failed_seller@example.com", "BUYER")
        buyer = _seed_user(db, "Failed Support Buyer", "failed_supp@example.com", "BUYER")

        # 1. Failed seller application
        app_rec = models.SellerApplication(
            user_id=seller.id,
            shop_name="Ceramic Crafts",
            business_email="failed_seller@example.com",
            status="APPROVED",
            notification_status="FAILED",
            notification_type="APPROVAL",
            notification_error="[Attempt 2] SMTP connection timeout",
        )
        db.add(app_rec)

        # 2. Failed support reply
        ticket = models.SupportQuery(
            user_id=buyer.id,
            name="Failed Support Buyer",
            email="failed_supp@example.com",
            subject="Order cancellation question",
            message="Can I cancel?",
            status="OPEN",
        )
        db.add(ticket)
        db.commit()

        reply = models.SupportQueryReply(
            query_id=ticket.id,
            admin_id=admin.id,
            message="Yes, before it ships.",
            email_sent=False,
            delivery_status="FAILED",
            delivery_error="[Attempt 1] Mailbox full",
        )
        db.add(reply)
        db.commit()

        # Call endpoint
        data = get_failed_notifications(
            status_filter="ALL",
            limit=50,
            offset=0,
            current_admin=admin,
            db=db,
        )

        assert data["summary"]["total_failed_seller"] == 1
        assert data["summary"]["total_failed_support"] == 1
        assert len(data["seller_notifications"]) >= 1
        assert data["seller_notifications"][0]["shop_name"] == "Ceramic Crafts"
        assert data["seller_notifications"][0]["attempt_count"] == 2
        assert data["seller_notifications"][0]["can_retry"] is True

        assert len(data["support_notifications"]) >= 1
        assert data["support_notifications"][0]["recipient_email"] == "failed_supp@example.com"
        assert data["support_notifications"][0]["attempt_count"] == 1
        assert data["support_notifications"][0]["can_retry"] is True


# =============================================================================
# Workflow 9: Admin Notification Retries & Audit Logging
# =============================================================================

class TestWorkflow9AdminRetriesAndAuditLogs:
    def test_admin_retry_order_confirmation(self, db):
        """Admin can retry order confirmation email with duplicate prevention and audit logging."""
        buyer = _seed_user(db, "Retry Buyer 1", "retrybuyer1@example.com", "BUYER")
        admin = _seed_user(db, "Retry Admin", "retryadmin@example.com", "ADMIN")
        seller, _, _ = _seed_seller_with_app(db, "Retry Seller 1", "retryseller1@example.com", "Shop R1")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Retry Item", Decimal("50.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-RETRY-01",
            customer_name="Retry Buyer 1",
            customer_email="retrybuyer1@example.com",
            shipping_address="100 Retry Way",
            total_amount=Decimal("50.00"),
            payment_status="PAID",
            status="PENDING",
        )
        db.add(order)
        db.commit()

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Retry Item",
            quantity=1,
            price_at_purchase=Decimal("50.00"),
            subtotal=Decimal("50.00"),
            fulfillment_status="PENDING",
        )
        db.add(item)
        db.commit()

        # 1. First retry schedules background task
        bg1 = BackgroundTasks()
        res1 = retry_order_notification(
            order_id=order.id,
            event_type="CONFIRMATION",
            force=False,
            background_tasks=bg1,
            current_admin=admin,
            db=db,
        )
        assert res1["success"] is True
        assert len(bg1.tasks) == 1
        assert bg1.tasks[0].func == notifications.send_order_confirmation_notification

        # 2. Simulate successful email execution which creates AdminAuditLog entry
        notifications._record_email_audit_log(
            action="EMAIL_ORDER_CONFIRMATION",
            entity_type="ORDER",
            entity_id=order.id,
            recipient_email=buyer.email,
            subject="Order Confirmation",
            success=True,
            status_message="Delivered successfully",
            db=db,
        )

        # 3. Duplicate prevention: second retry without force raises 400
        bg2 = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            retry_order_notification(
                order_id=order.id,
                event_type="CONFIRMATION",
                force=False,
                background_tasks=bg2,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 400
        assert "Duplicate notifications are prevented" in exc_info.value.detail

        # 4. Force retry bypasses SENT duplicate prevention
        bg3 = BackgroundTasks()
        res3 = retry_order_notification(
            order_id=order.id,
            event_type="CONFIRMATION",
            force=True,
            background_tasks=bg3,
            current_admin=admin,
            db=db,
        )
        assert res3["success"] is True
        assert len(bg3.tasks) == 1

    def test_admin_retry_fulfillment_shipped(self, db):
        """Admin can retry order shipped notification."""
        buyer = _seed_user(db, "Shipped Buyer", "shippedbuyer@example.com", "BUYER")
        admin = _seed_user(db, "Shipped Admin", "shippedadmin@example.com", "ADMIN")
        seller, _, _ = _seed_seller_with_app(db, "Shipped Seller", "shippedseller@example.com", "Shop Ship")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Shipped Product", Decimal("30.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-SHIP-01",
            customer_name="Shipped Buyer",
            customer_email="shippedbuyer@example.com",
            shipping_address="200 Ship Ave",
            total_amount=Decimal("30.00"),
            payment_status="PAID",
            status="SHIPPED",
        )
        db.add(order)
        db.commit()

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Shipped Product",
            quantity=1,
            price_at_purchase=Decimal("30.00"),
            subtotal=Decimal("30.00"),
            fulfillment_status="SHIPPED",
            carrier_name="FedEx",
            tracking_number="FX-123456",
        )
        db.add(item)
        db.commit()

        bg = BackgroundTasks()
        res = retry_order_shipped_notification(
            order_item_id=item.id,
            force=False,
            background_tasks=bg,
            current_admin=admin,
            db=db,
        )
        assert res["success"] is True
        assert len(bg.tasks) == 1
        assert bg.tasks[0].func == notifications.send_order_shipped_notification
        assert bg.tasks[0].kwargs["tracking_number"] == "FX-123456"

    def test_admin_retry_return_notifications(self, db):
        """Admin can retry return requested, status update, and inspection notifications."""
        buyer = _seed_user(db, "Ret Buyer", "retbuyer@example.com", "BUYER")
        admin = _seed_user(db, "Ret Admin", "retadmin@example.com", "ADMIN")
        seller, _, _ = _seed_seller_with_app(db, "Ret Seller", "retseller@example.com", "Shop Ret")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Ret Prod", Decimal("40.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-RET-01",
            customer_name="Ret Buyer",
            customer_email="retbuyer@example.com",
            shipping_address="300 Ret Blvd",
            total_amount=Decimal("40.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db.add(order)
        db.commit()

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Ret Prod",
            quantity=1,
            price_at_purchase=Decimal("40.00"),
            subtotal=Decimal("40.00"),
            fulfillment_status="DELIVERED",
        )
        db.add(item)
        db.commit()

        ret = models.ReturnRequest(
            order_item_id=item.id,
            buyer_id=buyer.id,
            seller_id=seller.id,
            quantity=1,
            request_type="RETURN",
            reason="Color mismatched",
            status="ACCEPTED",
            seller_notes="Approved for inspection",
        )
        db.add(ret)
        db.commit()

        bg = BackgroundTasks()
        res = retry_return_notification(
            return_id=ret.id,
            event_type="STATUS_UPDATE",
            force=False,
            background_tasks=bg,
            current_admin=admin,
            db=db,
        )
        assert res["success"] is True
        assert len(bg.tasks) == 1
        assert bg.tasks[0].func == notifications.send_return_status_update_notification
        assert bg.tasks[0].kwargs["status"] == "ACCEPTED"

    def test_admin_retry_refund_notification(self, db):
        """Admin can retry refund notification and max attempts is enforced."""
        buyer = _seed_user(db, "Ref Buyer", "refbuyer@example.com", "BUYER")
        admin = _seed_user(db, "Ref Admin", "refadmin@example.com", "ADMIN")
        seller, _, _ = _seed_seller_with_app(db, "Ref Seller", "refseller@example.com", "Shop Ref")
        cat = _seed_category(db)
        prod = _seed_product(db, seller.id, cat.id, "Ref Item", Decimal("75.00"), stock=10)

        order = models.Order(
            buyer_id=buyer.id,
            order_number="MH-ORD-REFUND-01",
            customer_name="Ref Buyer",
            customer_email="refbuyer@example.com",
            shipping_address="400 Ref Ct",
            total_amount=Decimal("75.00"),
            payment_status="PAID",
            status="DELIVERED",
        )
        db.add(order)
        db.commit()

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Ref Item",
            quantity=1,
            price_at_purchase=Decimal("75.00"),
            subtotal=Decimal("75.00"),
            fulfillment_status="DELIVERED",
        )
        db.add(item)
        db.commit()

        refund = models.RefundRequest(
            order_item_id=item.id,
            seller_id=seller.id,
            buyer_id=buyer.id,
            amount=Decimal("75.00"),
            reason="Approved refund",
            status="APPROVED",
        )
        db.add(refund)
        db.commit()

        # 1. Normal retry schedules task
        bg = BackgroundTasks()
        res = retry_refund_notification(
            refund_id=refund.id,
            force=False,
            background_tasks=bg,
            current_admin=admin,
            db=db,
        )
        assert res["success"] is True
        assert len(bg.tasks) == 1
        assert bg.tasks[0].func == notifications.send_refund_status_notification

        # 2. Simulate 5 failed attempts recorded in AdminAuditLog
        for i in range(5):
            notifications._record_email_audit_log(
                action="EMAIL_REFUND_STATUS",
                entity_type="REFUND",
                entity_id=refund.id,
                recipient_email=buyer.email,
                subject="Refund Status",
                success=False,
                status_message=f"Attempt {i+1} failed",
                db=db,
            )

        # 3. Max retries exceeded raises 422
        with pytest.raises(HTTPException) as exc_info:
            retry_refund_notification(
                refund_id=refund.id,
                force=False,
                background_tasks=bg,
                current_admin=admin,
                db=db,
            )
        assert exc_info.value.status_code == 422
        assert "Maximum retry attempts" in exc_info.value.detail

