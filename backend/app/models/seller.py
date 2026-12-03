"""Boutique merchant models: notifications and seller audit logs."""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.types import JSON

from app.db.session import Base


class SellerNotification(Base):
    """Persistent in-app notification for boutique merchants."""
    __tablename__ = "seller_notifications"

    id = Column(Integer, primary_key=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    category = Column(String(50), nullable=False, index=True)  # 'ORDER', 'STOCK', 'RETURN', 'INQUIRY', 'SYSTEM'
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    link = Column(String(500), nullable=True)  # e.g. 'orders', 'inventory', 'returns', 'inquiries'
    is_read = Column(Boolean, nullable=False, default=False, server_default="false", index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    seller = relationship("User")


class SellerAuditLog(Base):
    """Chronological, immutable audit trail of actions performed on a merchant store."""
    __tablename__ = "seller_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    category = Column(String(50), nullable=False, index=True)  # 'PRODUCTS', 'INVENTORY', 'ORDERS', 'RETURNS_REFUNDS', 'PROFILE', 'DISCOUNTS', 'SECURITY'
    action = Column(String(100), nullable=False, index=True)  # e.g. 'PRODUCT_CREATED', 'STOCK_ADJUSTED', etc.
    entity_type = Column(String(50), nullable=True)  # 'product', 'order_item', 'profile'
    entity_id = Column(Integer, nullable=True, index=True)
    entity_name = Column(String(200), nullable=True)
    previous_values = Column(JSONB().with_variant(JSON, "sqlite"), nullable=True)
    new_values = Column(JSONB().with_variant(JSON, "sqlite"), nullable=True)
    status = Column(String(20), nullable=False, default="SUCCESS")
    reason = Column(String(500), nullable=True)
    ip_address = Column(String(50), nullable=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    seller = relationship("User", foreign_keys=[seller_id])
    actor = relationship("User", foreign_keys=[actor_id])
