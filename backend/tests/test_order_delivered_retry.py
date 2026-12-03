import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.api.routes.admin import (  # noqa: E402
    retry_order_delivered_notification,
    retry_order_shipped_notification,
)
from app.db.session import Base  # noqa: E402
from app.integrations.email_templates import build_order_delivered_email  # noqa: E402
from app.models.admin import AdminAuditLog  # noqa: E402
from app.models.order import Order, OrderItem  # noqa: E402
from app.models.product import Category, Product  # noqa: E402
from app.models.user import User  # noqa: E402

engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base.metadata.create_all(bind=engine)


@pytest.fixture
def db_session():
    db = TestingSessionLocal()
    # Clean up tables
    db.query(AdminAuditLog).delete()
    db.query(OrderItem).delete()
    db.query(Order).delete()
    db.query(Product).delete()
    db.query(Category).delete()
    db.query(User).delete()
    db.commit()

    cat = Category(id=1, name="Crafts", slug="crafts")
    admin = User(
        id=999,
        email="admin@markethub.test",
        name="Admin User",
        role="ADMIN",
        account_status="ACTIVE",
    )
    buyer = User(
        id=101,
        email="buyer@example.com",
        name="Buyer One",
        role="BUYER",
        account_status="ACTIVE",
    )
    product = Product(
        id=201,
        seller_id=1,
        category_id=1,
        name="Handcrafted Ceramic Vase",
        price=Decimal("49.99"),
        stock_quantity=10,
    )
    order = Order(
        id=301,
        order_number="MH-ORD-301",
        buyer_id=buyer.id,
        customer_name="Buyer One",
        customer_email="buyer@example.com",
        shipping_address="123 Market St, Craft City",
        status="DELIVERED",
        total_amount=Decimal("49.99"),
    )
    item = OrderItem(
        id=401,
        order_id=order.id,
        seller_id=1,
        product_id=product.id,
        product_name_snapshot="Handcrafted Ceramic Vase",
        quantity=1,
        price_at_purchase=Decimal("49.99"),
        fulfillment_status="DELIVERED",
        delivered_at=datetime.now(timezone.utc),
    )
    db.add_all([cat, admin, buyer, product, order, item])
    db.commit()

    yield db
    db.close()


def test_badge_delivered_css_presence():
    """Verify that .badge-delivered and .badge-pending CSS rules are present in email template output."""
    content = build_order_delivered_email(
        customer_name="Alice",
        order_number="MH-ORD-900",
        item_name="Ceramic Cup",
        delivery_date="November 16, 2026",
    )
    assert ".badge-delivered" in content.html
    assert "background-color: #dcfce7;" in content.html
    assert ".badge-pending" in content.html
    assert "badge-delivered" in content.html


def test_retry_delivered_not_found(db_session):
    """Verify 404 is returned if order item does not exist."""
    admin = db_session.query(User).filter(User.role == "ADMIN").first()
    with pytest.raises(HTTPException) as exc_info:
        retry_order_delivered_notification(
            order_item_id=99999,
            force=False,
            background_tasks=None,
            current_admin=admin,
            db=db_session,
        )
    assert exc_info.value.status_code == 404
    assert "Order item not found" in exc_info.value.detail


@patch("app.api.routes.admin.send_order_delivered_notification")
def test_retry_delivered_duplicate_prevention(mock_send, db_session):
    """Verify duplicate prevention raises 400 when notification already sent without force."""
    admin = db_session.query(User).filter(User.role == "ADMIN").first()
    # Insert audit log showing successful delivery
    audit = AdminAuditLog(
        admin_name="SYSTEM_NOTIFICATION",
        action="EMAIL_ORDER_DELIVERED",
        entity_type="ORDER_ITEM",
        entity_id="401",
        reason="[SUCCESS] Email delivered successfully",
        new_value={"status": "SENT"},
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(audit)
    db_session.commit()

    with pytest.raises(HTTPException) as exc_info:
        retry_order_delivered_notification(
            order_item_id=401,
            force=False,
            background_tasks=None,
            current_admin=admin,
            db=db_session,
        )
    assert exc_info.value.status_code == 400
    assert "Duplicate notifications are prevented" in exc_info.value.detail
    mock_send.assert_not_called()


@patch("app.api.routes.admin.send_order_delivered_notification")
def test_retry_delivered_with_force_override(mock_send, db_session):
    """Verify force=True overrides duplicate protection and executes retry without altering order state."""
    admin = db_session.query(User).filter(User.role == "ADMIN").first()
    audit = AdminAuditLog(
        admin_name="SYSTEM_NOTIFICATION",
        action="EMAIL_ORDER_DELIVERED",
        entity_type="ORDER_ITEM",
        entity_id="401",
        reason="[SUCCESS] Email delivered successfully",
        new_value={"status": "SENT"},
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(audit)
    db_session.commit()

    mock_send.return_value = (True, "Email redelivered via retry")

    result = retry_order_delivered_notification(
        order_item_id=401,
        force=True,
        background_tasks=None,
        current_admin=admin,
        db=db_session,
    )
    assert result["success"] is True
    assert result["delivery_status"] == "SENT"
    mock_send.assert_called_once()
    assert mock_send.call_args.kwargs["force"] is True

    # Verify order and item state remains completely intact (NO mutation)
    item = db_session.query(OrderItem).filter(OrderItem.id == 401).first()
    order = db_session.query(Order).filter(Order.id == 301).first()
    assert item.fulfillment_status == "DELIVERED"
    assert order.status == "DELIVERED"


@patch("app.api.routes.admin.send_order_delivered_notification")
def test_fulfillment_retry_route_with_delivered_event(mock_send, db_session):
    """Verify retry_order_shipped_notification with event_type=DELIVERED routes to delivered retry."""
    admin = db_session.query(User).filter(User.role == "ADMIN").first()
    mock_send.return_value = (True, "Email delivered")

    result = retry_order_shipped_notification(
        order_item_id=401,
        event_type="DELIVERED",
        force=True,
        background_tasks=None,
        current_admin=admin,
        db=db_session,
    )
    assert result["success"] is True
    assert result["delivery_status"] == "SENT"
    mock_send.assert_called_once()
