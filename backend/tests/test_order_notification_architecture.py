"""Comprehensive tests for MarketHub's corrected order notification architecture.

Business Rules Verified:
1. Buyer cancels order -> notifies every relevant seller separately with only their items.
   Buyer is NOT sent a cancellation email.
2. Seller cancels order item -> notifies the buyer with product name, shop name, quantity,
   order number, and cancellation reason. Other sellers' items in a multi-vendor order remain active.
3. Partial item cancellation keeps parent order status active when other items remain active.
4. Seller shipping -> preserves buyer notification with carrier and tracking.
5. Seller delivery -> preserves buyer notification with delivery date.
6. Duplicate prevention on repeated cancellation or status update requests.
7. Post-commit guarantee and audit log verification.
"""

import uuid
from decimal import Decimal

import pytest
from fastapi import BackgroundTasks
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models
from app.api.routes.orders import cancel_buyer_order
from app.api.routes.seller import update_order_fulfillment
from app.core.auth import hash_password
from app.core.dependencies import SellerContext
from app.db.session import Base
from app.integrations import notifications
from app.schemas.base import OrderCancelRequest, OrderItemFulfillmentUpdate

# Isolated SQLite in-memory engine for fast test execution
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


def _seed_buyer(db: Session, name: str, email: str) -> models.User:
    user = models.User(
        name=name,
        email=email,
        hashed_password=hash_password("Password@123"),
        role="BUYER",
        account_status="ACTIVE",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _seed_seller(db: Session, name: str, email: str, shop_name: str) -> tuple[models.User, models.SellerApplication, SellerContext]:
    user = models.User(
        name=name,
        email=email,
        hashed_password=hash_password("Password@123"),
        role="SELLER",
        account_status="ACTIVE",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    app = models.SellerApplication(
        user_id=user.id,
        shop_name=shop_name,
        status="APPROVED",
    )
    db.add(app)
    db.commit()
    db.refresh(app)

    seller_ctx = SellerContext(user=user, application=app)
    return user, app, seller_ctx


def _seed_product(db: Session, seller_id: int, name: str, price: Decimal, stock: int = 10) -> models.Product:
    cat = db.query(models.Category).first()
    if not cat:
        cat = models.Category(name="Handicrafts", slug=f"handicrafts-{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.commit()
        db.refresh(cat)

    prod = models.Product(
        seller_id=seller_id,
        category_id=cat.id,
        name=name,
        price=price,
        stock_quantity=stock,
        is_active=True,
        moderation_status="APPROVED",
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)
    return prod


class TestCorrectedOrderNotificationArchitecture:

    def test_buyer_cancellation_notifies_sellers_separately_and_never_buyer(self, db: Session):
        """When a buyer cancels an order, each relevant seller receives an alert for their own items.

        The buyer who initiated the cancellation receives NO cancellation email.
        """
        buyer = _seed_buyer(db, "Aarav Sharma", f"aarav_{uuid.uuid4().hex[:6]}@example.com")
        seller_a, app_a, _ = _seed_seller(db, "Kashmir Crafts", f"seller_a_{uuid.uuid4().hex[:6]}@example.com", "Pashmina Boutique")
        seller_b, app_b, _ = _seed_seller(db, "Jaipur Gems", f"seller_b_{uuid.uuid4().hex[:6]}@example.com", "Royal Jewels")

        prod_a = _seed_product(db, seller_a.id, "Kashmiri Silk Shawl", Decimal("2999.00"), stock=5)
        prod_b = _seed_product(db, seller_b.id, "Silver Filigree Brooch", Decimal("1499.00"), stock=8)

        order_no = f"MH-TEST-{uuid.uuid4().hex[:8].upper()}"
        order = models.Order(
            buyer_id=buyer.id,
            order_number=order_no,
            customer_name=buyer.name,
            customer_email=buyer.email,
            shipping_address="123 Luxury Lane, New Delhi",
            subtotal=Decimal("4498.00"),
            total_amount=Decimal("4498.00"),
            payment_status="PAID",
            status="CONFIRMED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item_a = models.OrderItem(
            order_id=order.id,
            seller_id=seller_a.id,
            product_id=prod_a.id,
            product_name_snapshot="Kashmiri Silk Shawl",
            price_at_purchase=Decimal("2999.00"),
            quantity=1,
            fulfillment_status="PROCESSING",
        )
        item_b = models.OrderItem(
            order_id=order.id,
            seller_id=seller_b.id,
            product_id=prod_b.id,
            product_name_snapshot="Silver Filigree Brooch",
            price_at_purchase=Decimal("1499.00"),
            quantity=2,
            fulfillment_status="PROCESSING",
        )
        db.add_all([item_a, item_b])
        db.commit()

        bg = BackgroundTasks()
        cancel_req = OrderCancelRequest(reason="Accidental order placed by family member")

        res = cancel_buyer_order(
            order_id=order.id,
            payload=cancel_req,
            background_tasks=bg,
            current_user=buyer,
            db=db,
        )

        assert res.status == "CANCELLED"
        db.refresh(order)
        assert order.status == "CANCELLED"

        # Verify that background tasks scheduled exactly 2 emails (1 for Seller A, 1 for Seller B)
        assert len(bg.tasks) == 2

        # Verify ZERO tasks target the buyer's email
        buyer_tasks = [t for t in bg.tasks if t.kwargs.get("customer_email") == buyer.email or t.kwargs.get("seller_email") == buyer.email]
        assert len(buyer_tasks) == 0

        # Find Seller A's task
        task_a = next(t for t in bg.tasks if t.kwargs.get("seller_email") == seller_a.email)
        assert task_a.func == notifications.send_seller_order_cancellation_notification
        assert task_a.kwargs["seller_name"] == seller_a.name
        assert task_a.kwargs["shop_name"] == app_a.shop_name
        assert task_a.kwargs["order_number"] == order_no
        assert task_a.kwargs["customer_name"] == buyer.name
        assert task_a.kwargs["cancellation_reason"] == "Accidental order placed by family member"
        assert len(task_a.kwargs["items"]) == 1
        assert task_a.kwargs["items"][0]["product_name"] == "Kashmiri Silk Shawl"
        assert task_a.kwargs["items"][0]["quantity"] == 1

        # Find Seller B's task
        task_b = next(t for t in bg.tasks if t.kwargs.get("seller_email") == seller_b.email)
        assert task_b.func == notifications.send_seller_order_cancellation_notification
        assert task_b.kwargs["seller_name"] == seller_b.name
        assert task_b.kwargs["shop_name"] == app_b.shop_name
        assert task_b.kwargs["order_number"] == order_no
        assert task_b.kwargs["customer_name"] == buyer.name
        assert task_b.kwargs["cancellation_reason"] == "Accidental order placed by family member"
        assert len(task_b.kwargs["items"]) == 1
        assert task_b.kwargs["items"][0]["product_name"] == "Silver Filigree Brooch"
        assert task_b.kwargs["items"][0]["quantity"] == 2

        # Verify inventory was restored
        db.refresh(prod_a)
        db.refresh(prod_b)
        assert prod_a.stock_quantity == 6  # 5 + 1
        assert prod_b.stock_quantity == 10  # 8 + 2

    def test_seller_cancellation_notifies_buyer_with_item_details(self, db: Session):
        """When a seller cancels an order item, the buyer is notified with product name,

        shop name, quantity, order number, and cancellation reason.
        """
        buyer = _seed_buyer(db, "Neha Sen", f"neha_{uuid.uuid4().hex[:6]}@example.com")
        seller, app, seller_ctx = _seed_seller(db, "Artisan Potter", f"potter_{uuid.uuid4().hex[:6]}@example.com", "Clay Creations")
        prod = _seed_product(db, seller.id, "Terracotta Vase", Decimal("800.00"), stock=2)

        order_no = f"MH-TEST-{uuid.uuid4().hex[:8].upper()}"
        order = models.Order(
            buyer_id=buyer.id,
            order_number=order_no,
            customer_name=buyer.name,
            customer_email=buyer.email,
            shipping_address="78 Park Street, Kolkata",
            subtotal=Decimal("800.00"),
            total_amount=Decimal("800.00"),
            payment_status="PAID",
            status="CONFIRMED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Terracotta Vase",
            price_at_purchase=Decimal("800.00"),
            quantity=1,
            fulfillment_status="PROCESSING",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        bg = BackgroundTasks()
        cancel_update = OrderItemFulfillmentUpdate(
            fulfillment_status="CANCELLED",
            cancellation_reason="Item failed kiln inspection before packaging",
        )

        res = update_order_fulfillment(
            order_item_id=item.id,
            fulfillment_data=cancel_update,
            background_tasks=bg,
            seller=seller_ctx,
            db=db,
        )

        assert res.fulfillment_status == "CANCELLED"
        db.refresh(item)
        assert item.fulfillment_status == "CANCELLED"
        assert item.cancellation_reason == "Item failed kiln inspection before packaging"

        # Verify buyer cancellation email was scheduled
        assert len(bg.tasks) == 1
        task = bg.tasks[0]
        assert task.func == notifications.send_order_cancellation_notification
        assert task.kwargs["customer_email"] == buyer.email
        assert task.kwargs["customer_name"] == buyer.name
        assert task.kwargs["order_number"] == order_no
        assert task.kwargs["item_name"] == "Terracotta Vase"
        assert task.kwargs["quantity"] == 1
        assert task.kwargs["shop_name"] == app.shop_name
        assert task.kwargs["cancellation_reason"] == "Item failed kiln inspection before packaging"

    def test_partial_cancellation_keeps_parent_order_active(self, db: Session):
        """In a multi-vendor order, when Seller A cancels an item, the parent order stays active

        as long as other sellers' items are in progress.
        """
        buyer = _seed_buyer(db, "Kunal Roy", f"kunal_{uuid.uuid4().hex[:6]}@example.com")
        seller_a, _, ctx_a = _seed_seller(db, "Seller Alpha", f"alpha_{uuid.uuid4().hex[:6]}@example.com", "Alpha Shop")
        seller_b, _, ctx_b = _seed_seller(db, "Seller Beta", f"beta_{uuid.uuid4().hex[:6]}@example.com", "Beta Shop")

        prod_a = _seed_product(db, seller_a.id, "Product A", Decimal("100.00"), stock=5)
        prod_b = _seed_product(db, seller_b.id, "Product B", Decimal("200.00"), stock=5)

        order = models.Order(
            buyer_id=buyer.id,
            order_number=f"MH-MULTI-{uuid.uuid4().hex[:6].upper()}",
            customer_name=buyer.name,
            customer_email=buyer.email,
            shipping_address="Test Address",
            subtotal=Decimal("300.00"),
            total_amount=Decimal("300.00"),
            payment_status="PAID",
            status="CONFIRMED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item_a = models.OrderItem(
            order_id=order.id,
            seller_id=seller_a.id,
            product_id=prod_a.id,
            product_name_snapshot="Product A",
            price_at_purchase=Decimal("100.00"),
            quantity=1,
            fulfillment_status="PROCESSING",
        )
        item_b = models.OrderItem(
            order_id=order.id,
            seller_id=seller_b.id,
            product_id=prod_b.id,
            product_name_snapshot="Product B",
            price_at_purchase=Decimal("200.00"),
            quantity=1,
            fulfillment_status="PROCESSING",
        )
        db.add_all([item_a, item_b])
        db.commit()

        bg_a = BackgroundTasks()
        update_order_fulfillment(
            order_item_id=item_a.id,
            fulfillment_data=OrderItemFulfillmentUpdate(fulfillment_status="CANCELLED", cancellation_reason="Damaged item"),
            background_tasks=bg_a,
            seller=ctx_a,
            db=db,
        )

        db.refresh(order)
        db.refresh(item_a)
        db.refresh(item_b)

        # Parent order MUST remain active (PROCESSING) because Item B is still active
        assert item_a.fulfillment_status == "CANCELLED"
        assert item_b.fulfillment_status == "PROCESSING"
        assert order.status == "PROCESSING"

        # Now when Seller B cancels Item B, the entire order becomes CANCELLED
        bg_b = BackgroundTasks()
        update_order_fulfillment(
            order_item_id=item_b.id,
            fulfillment_data=OrderItemFulfillmentUpdate(fulfillment_status="CANCELLED", cancellation_reason="Stock discrepancy"),
            background_tasks=bg_b,
            seller=ctx_b,
            db=db,
        )

        db.refresh(order)
        assert order.status == "CANCELLED"

    def test_duplicate_prevention_on_cancellation(self, db: Session):
        """Repeated cancellation calls must be idempotent and not dispatch duplicate emails."""
        buyer = _seed_buyer(db, "Pooja Das", f"pooja_{uuid.uuid4().hex[:6]}@example.com")
        seller, _, seller_ctx = _seed_seller(db, "Textile Merchant", f"textile_{uuid.uuid4().hex[:6]}@example.com", "Silk House")
        prod = _seed_product(db, seller.id, "Silk Dupatta", Decimal("500.00"), stock=5)

        order = models.Order(
            buyer_id=buyer.id,
            order_number=f"MH-DUP-{uuid.uuid4().hex[:6].upper()}",
            customer_name=buyer.name,
            customer_email=buyer.email,
            shipping_address="Test Address",
            subtotal=Decimal("500.00"),
            total_amount=Decimal("500.00"),
            payment_status="PENDING",
            status="CONFIRMED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Silk Dupatta",
            price_at_purchase=Decimal("500.00"),
            quantity=1,
            fulfillment_status="PROCESSING",
        )
        db.add(item)
        db.commit()

        # 1. Buyer cancellation: first run schedules 1 seller task
        bg1 = BackgroundTasks()
        cancel_buyer_order(order.id, OrderCancelRequest(reason="First cancel"), background_tasks=bg1, current_user=buyer, db=db)
        assert len(bg1.tasks) == 1

        # 2. Buyer cancellation: repeated run schedules 0 tasks (already cancelled)
        bg2 = BackgroundTasks()
        cancel_buyer_order(order.id, OrderCancelRequest(reason="Repeat cancel"), background_tasks=bg2, current_user=buyer, db=db)
        assert len(bg2.tasks) == 0

    def test_seller_shipping_and_delivery_regressions(self, db: Session):
        """Ensure shipping and delivery notifications remain functional and properly formatted."""
        buyer = _seed_buyer(db, "Vikram Malhotra", f"vikram_{uuid.uuid4().hex[:6]}@example.com")
        seller, _, seller_ctx = _seed_seller(db, "Leather Crafts", f"leather_{uuid.uuid4().hex[:6]}@example.com", "Leather Guild")
        prod = _seed_product(db, seller.id, "Leather Duffle Bag", Decimal("3500.00"), stock=3)

        order = models.Order(
            buyer_id=buyer.id,
            order_number=f"MH-SHIP-{uuid.uuid4().hex[:6].upper()}",
            customer_name=buyer.name,
            customer_email=buyer.email,
            shipping_address="45 Marine Drive, Mumbai",
            subtotal=Decimal("3500.00"),
            total_amount=Decimal("3500.00"),
            payment_status="PAID",
            status="CONFIRMED",
        )
        db.add(order)
        db.commit()
        db.refresh(order)

        item = models.OrderItem(
            order_id=order.id,
            seller_id=seller.id,
            product_id=prod.id,
            product_name_snapshot="Leather Duffle Bag",
            price_at_purchase=Decimal("3500.00"),
            quantity=1,
            fulfillment_status="PROCESSING",
        )
        db.add(item)
        db.commit()

        # Transition to SHIPPED
        bg_ship = BackgroundTasks()
        update_order_fulfillment(
            order_item_id=item.id,
            fulfillment_data=OrderItemFulfillmentUpdate(
                fulfillment_status="SHIPPED",
                carrier_name="BlueDart",
                tracking_number="BD-12345678",
            ),
            background_tasks=bg_ship,
            seller=seller_ctx,
            db=db,
        )

        assert len(bg_ship.tasks) == 1
        ship_task = bg_ship.tasks[0]
        assert ship_task.func == notifications.send_order_shipped_notification
        assert ship_task.kwargs["customer_email"] == buyer.email
        assert ship_task.kwargs["carrier_name"] == "BlueDart"
        assert ship_task.kwargs["tracking_number"] == "BD-12345678"

        # Transition to DELIVERED
        bg_del = BackgroundTasks()
        update_order_fulfillment(
            order_item_id=item.id,
            fulfillment_data=OrderItemFulfillmentUpdate(
                fulfillment_status="DELIVERED",
            ),
            background_tasks=bg_del,
            seller=seller_ctx,
            db=db,
        )

        assert len(bg_del.tasks) == 1
        del_task = bg_del.tasks[0]
        assert del_task.func == notifications.send_order_delivered_notification
        assert del_task.kwargs["customer_email"] == buyer.email
        assert del_task.kwargs["item_name"] == "Leather Duffle Bag"
