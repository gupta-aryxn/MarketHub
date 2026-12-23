"""Orders, order items, returns, reverse logistics pickups, and refund requests."""

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from app.core.crypto import EncryptedString
from app.db.session import Base


class IdempotencyKey(Base):
    """Stores idempotent checkout responses and request payload hashes scoped per user."""
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_idempotency_user_key"),
        Index("ix_idempotency_keys_expires_at", "expires_at"),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key = Column(String(128), nullable=False)
    request_hash = Column(String(64), nullable=False)
    response_status_code = Column(Integer, nullable=False)
    response_body = Column(JSON, nullable=False)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)

    order = relationship("Order")


class Order(Base):
    """Parent customer order containing shipping info and overall status."""
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    order_number = Column(String(50), unique=True, index=True, nullable=True)
    idempotency_key = Column(String(128), unique=True, index=True, nullable=True)
    buyer_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    customer_name = Column(EncryptedString("orders.customer_name"), nullable=False)
    customer_email = Column(String(255), nullable=False)
    shipping_address = Column(EncryptedString("orders.shipping_address"), nullable=False)
    total_amount = Column(Numeric(10, 2), nullable=False)
    subtotal = Column(Numeric(10, 2), nullable=True)
    shipping_fee = Column(Numeric(10, 2), nullable=False, default=0.00)
    discount_amount = Column(Numeric(10, 2), nullable=False, default=0.00)
    payment_status = Column(String(20), nullable=False, default="PENDING")
    payment_method = Column(String(30), nullable=False, default="COD")
    status = Column(String(30), nullable=False, default="CONFIRMED")
    shipping_phone = Column(EncryptedString("orders.shipping_phone"), nullable=True)
    shipping_city = Column(String(100), nullable=True)
    shipping_state = Column(String(100), nullable=True)
    shipping_pincode = Column(String(10), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    buyer = relationship("User", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan", order_by="OrderItem.id.asc()")


class OrderItem(Base):
    """Multi-vendor line item for an order. Belongs to a specific seller."""
    __tablename__ = "order_items"

    id = Column(Integer, primary_key=True, index=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False, index=True)
    variant_id = Column(Integer, ForeignKey("product_variants.id", ondelete="SET NULL"), nullable=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    quantity = Column(Integer, nullable=False, default=1)
    price_at_purchase = Column(Numeric(10, 2), nullable=False)
    subtotal = Column(Numeric(10, 2), nullable=True)
    product_name_snapshot = Column(String(200), nullable=True)
    variant_title_snapshot = Column(String(150), nullable=True)
    sku_snapshot = Column(String(100), nullable=True)
    fulfillment_status = Column(String(20), nullable=False, default="PROCESSING")
    carrier_name = Column(String(100), nullable=True)
    tracking_number = Column(String(100), nullable=True)
    shipped_at = Column(DateTime(timezone=True), nullable=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    cancellation_reason = Column(String(255), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    order = relationship("Order", back_populates="items")
    product = relationship("Product")
    variant = relationship("ProductVariant")
    seller = relationship("User")
    return_requests = relationship("ReturnRequest", back_populates="order_item", cascade="all, delete-orphan")
    refund_requests = relationship("RefundRequest", back_populates="order_item", cascade="all, delete-orphan")


class ReturnRequest(Base):
    """Buyer return, exchange, or replacement request."""
    __tablename__ = "return_requests"

    id = Column(Integer, primary_key=True, index=True)
    order_item_id = Column(Integer, ForeignKey("order_items.id"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    buyer_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    quantity = Column(Integer, nullable=False, default=1)
    reason = Column(String(255), nullable=False)
    request_type = Column(String(20), nullable=False, default="RETURN")
    requested_variant_id = Column(
        Integer,
        ForeignKey("product_variants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status = Column(String(30), nullable=False, default="PENDING")
    seller_notes = Column(Text, nullable=True)
    price_difference_amount = Column(Numeric(10, 2), nullable=True)
    price_difference_status = Column(String(20), nullable=True)
    evidence_urls = Column(Text, nullable=True)
    inventory_reserved = Column(Boolean, nullable=False, default=False)
    inspection_passed = Column(Boolean, nullable=True)
    inspection_notes = Column(Text, nullable=True)
    replacement_carrier_name = Column(String(100), nullable=True)
    replacement_tracking_number = Column(String(100), nullable=True)
    replacement_tracking_url = Column(String(500), nullable=True)
    replacement_dispatched_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    order_item = relationship("OrderItem", back_populates="return_requests")
    seller = relationship("User", foreign_keys=[seller_id])
    buyer = relationship("User", foreign_keys=[buyer_id])
    requested_variant = relationship("ProductVariant", foreign_keys=[requested_variant_id])

    pickup = relationship(
        "ReturnPickup",
        back_populates="return_request",
        uselist=False,
        cascade="all, delete-orphan",
    )
    tracking_events = relationship(
        "ReturnTrackingEvent",
        back_populates="return_request",
        cascade="all, delete-orphan",
        order_by="ReturnTrackingEvent.created_at.asc()",
    )


class ReturnPickup(Base):
    """Pickup and reverse-shipment details for a return request."""
    __tablename__ = "return_pickups"

    id = Column(Integer, primary_key=True, index=True)
    return_request_id = Column(
        Integer,
        ForeignKey("return_requests.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    pickup_mode = Column(String(20), nullable=False, default="MANUAL")
    status = Column(String(30), nullable=False, default="NOT_SCHEDULED")

    pickup_name = Column(String(100), nullable=True)
    pickup_phone = Column(String(20), nullable=True)
    pickup_address = Column(String(500), nullable=True)
    pickup_city = Column(String(100), nullable=True)
    pickup_state = Column(String(100), nullable=True)
    pickup_pincode = Column(String(20), nullable=True)

    scheduled_at = Column(DateTime(timezone=True), nullable=True)
    picked_up_at = Column(DateTime(timezone=True), nullable=True)
    received_at = Column(DateTime(timezone=True), nullable=True)

    courier_name = Column(String(100), nullable=True)
    tracking_number = Column(String(100), nullable=True)
    tracking_url = Column(String(500), nullable=True)

    provider_order_id = Column(String(100), nullable=True)
    provider_shipment_id = Column(String(100), nullable=True)
    provider_awb = Column(String(100), nullable=True)

    failure_reason = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    return_request = relationship("ReturnRequest", back_populates="pickup")


class ReturnTrackingEvent(Base):
    """Timeline of pickup, transit, inspection and return updates."""
    __tablename__ = "return_tracking_events"

    id = Column(Integer, primary_key=True, index=True)
    return_request_id = Column(
        Integer,
        ForeignKey("return_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = Column(String(40), nullable=False)
    description = Column(Text, nullable=False)
    location = Column(String(255), nullable=True)
    source = Column(String(20), nullable=False, default="MANUAL")
    created_by_user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    return_request = relationship("ReturnRequest", back_populates="tracking_events")
    created_by = relationship("User", foreign_keys=[created_by_user_id])


class RefundRequest(Base):
    """Refund request linked to an order item."""
    __tablename__ = "refund_requests"

    id = Column(Integer, primary_key=True, index=True)
    order_item_id = Column(Integer, ForeignKey("order_items.id"), nullable=False, index=True)
    seller_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    buyer_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    amount = Column(Numeric(10, 2), nullable=False)
    reason = Column(String(255), nullable=False)
    return_request_id = Column(
        Integer,
        ForeignKey("return_requests.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        index=True,
    )
    status = Column(String(20), nullable=False, default="REQUESTED")
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    order_item = relationship("OrderItem", back_populates="refund_requests")
    return_request = relationship("ReturnRequest")
    seller = relationship("User", foreign_keys=[seller_id])
    buyer = relationship("User", foreign_keys=[buyer_id])
