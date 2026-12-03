"""Seller Offer database model for promotional and discount pricing."""

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import relationship

from app.db.session import Base


class SellerOffer(Base):
    """Seller-created product or variant promotional offer subject to Admin approval."""
    __tablename__ = "seller_offers"

    id = Column(Integer, primary_key=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    variant_id = Column(Integer, ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=True, index=True)

    title = Column(String(150), nullable=True)
    discount_type = Column(String(20), nullable=False, default="FIXED_PRICE")
    discount_value = Column(Numeric(10, 2), nullable=True)
    offer_price = Column(Numeric(10, 2), nullable=False)
    original_price = Column(Numeric(10, 2), nullable=False)

    start_date = Column(DateTime(timezone=True), nullable=False)
    end_date = Column(DateTime(timezone=True), nullable=False)

    status = Column(String(20), nullable=False, default="DRAFT", index=True)
    # Lifecycle: DRAFT, PENDING, APPROVED, ACTIVE, PAUSED, REJECTED, EXPIRED, ENDED

    rejection_reason = Column(String(500), nullable=True)
    reviewed_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)

    admin_action_reason = Column(String(500), nullable=True)
    paused_by_admin = Column(Boolean, nullable=False, default=False, server_default="false")
    ended_at = Column(DateTime(timezone=True), nullable=True)
    ended_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    seller = relationship("User", foreign_keys=[seller_id])
    product = relationship("Product")
    variant = relationship("ProductVariant")
    reviewer = relationship("User", foreign_keys=[reviewed_by])
    ended_by_user = relationship("User", foreign_keys=[ended_by])

    __table_args__ = (
        Index("ix_seller_offers_seller_status", "seller_id", "status"),
        Index("ix_seller_offers_product_status", "product_id", "status"),
        Index("ix_seller_offers_variant_status", "variant_id", "status"),
        Index("ix_seller_offers_validity", "start_date", "end_date"),
    )
