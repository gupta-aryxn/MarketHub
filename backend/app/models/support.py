"""Customer support queries and replies database models."""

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
from sqlalchemy.orm import relationship

from app.db.session import Base


class SupportQuery(Base):
    """Platform customer support tickets and user inquiries submitted via Contact Support."""
    __tablename__ = "support_queries"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    seller_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    is_public = Column(Boolean, default=False, nullable=False)
    name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    subject = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="OPEN", server_default="OPEN")
    admin_notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    replies = relationship(
        "SupportQueryReply",
        back_populates="query",
        cascade="all, delete-orphan",
        order_by="SupportQueryReply.created_at.asc()",
    )
    product = relationship("Product")
    seller = relationship("User", foreign_keys=[seller_id])


class SupportQueryReply(Base):
    """Customer-facing replies sent by administrators or sellers for a support ticket or inquiry."""
    __tablename__ = "support_query_replies"

    id = Column(Integer, primary_key=True, index=True)
    query_id = Column(Integer, ForeignKey("support_queries.id", ondelete="CASCADE"), nullable=False, index=True)
    admin_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    sender_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    sender_role = Column(String(20), default="ADMIN", nullable=False)
    message = Column(Text, nullable=False)
    email_sent = Column(Boolean, default=False, nullable=False)
    delivery_status = Column(String(50), default="SAVED_TO_HISTORY", nullable=False)
    delivery_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    query = relationship("SupportQuery", back_populates="replies")
    admin = relationship("User", foreign_keys=[admin_id])
    sender = relationship("User", foreign_keys=[sender_id])
